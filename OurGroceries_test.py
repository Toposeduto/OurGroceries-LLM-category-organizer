import asyncio
import json
import os
import re

import aiohttp
from ourgroceries import OurGroceries

username = os.environ['OG_USERNAME']
password = os.environ['OG_PASSWORD']
list_id = os.environ.get('OG_LIST_ID', '')

openrouter_api_key = os.environ['OPENROUTER_API_KEY']
openrouter_model = os.environ.get('OPENROUTER_MODEL', 'mistralai/mistral-medium-3.1')
OPENROUTER_URL = 'https://openrouter.ai/api/v1/chat/completions'

og = OurGroceries(username, password)


def extract_items(list_data):
    """Return a simple list of item names from a get_list_items response."""
    items = list_data.get('list', {}).get('items', [])
    return [item.get('value', '') for item in items if item.get('value')]


def extract_categories(category_data):
    """Return a simple list of category names from a get_category_items response."""
    categories = category_data.get('list', {}).get('items', [])
    return [cat.get('value', '') for cat in categories if cat.get('value')]


def extract_category_id_map(category_data):
    """Return a mapping of category name -> category id."""
    categories = category_data.get('list', {}).get('items', [])
    return {
        cat.get('value', ''): cat.get('id', '')
        for cat in categories
        if cat.get('value') and cat.get('id')
    }


def extract_uncategorized_items(list_data):
    """Return dicts with id and value for items that have no category assigned."""
    items = list_data.get('list', {}).get('items', [])
    return [
        {'id': item.get('id', ''), 'value': item.get('value', '')}
        for item in items
        if item.get('value') and item.get('id') and not item.get('categoryId')
    ]


def extract_all_items(list_data):
    """Return dicts with id, value and categoryId for every item on the list."""
    items = list_data.get('list', {}).get('items', [])
    return [
        {
            'id': item.get('id', ''),
            'value': item.get('value', ''),
            'categoryId': item.get('categoryId', ''),
        }
        for item in items
        if item.get('value') and item.get('id')
    ]


def capitalize_first(value):
    """Return value with its first letter uppercased, leaving the rest intact."""
    if not value:
        return value
    return value[0].upper() + value[1:]


def split_on_conjunction(value):
    """Split an item joined with a standalone 'e' (Italian for 'and').

    'Pollo e fagiolini' -> ['Pollo', 'fagiolini'].
    Items without a standalone 'e' are returned unchanged.
    """
    parts = [p.strip() for p in re.split(r'\be\b', value, flags=re.IGNORECASE)]
    parts = [p for p in parts if p]
    return parts if len(parts) > 1 else [value]


def parse_llm_json(text):
    """Parse a JSON object from an LLM response, tolerating markdown code fences."""
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[-1]
        if text.endswith('```'):
            text = text[: -len('```')]
        text = text.strip()
        if text.startswith('json'):
            text = text[len('json'):].strip()
    return json.loads(text)


async def reorganize_with_llm(session, items, categories):
    """Ask an LLM via OpenRouter to assign each item to an available category."""
    prompt = (
        'You are organizing a grocery shopping list.\n'
        'Assign each item to exactly one of the available categories.\n\n'
        f'Available categories:\n{json.dumps(categories, ensure_ascii=False, indent=2)}\n\n'
        f'Items to organize:\n{json.dumps(items, ensure_ascii=False, indent=2)}\n\n'
        'Respond ONLY with a JSON object mapping each item to a category '
        'from the available categories list.'
    )

    payload = {
        'model': openrouter_model,
        'messages': [{'role': 'user', 'content': prompt}],
    }
    headers = {
        'Authorization': f'Bearer {openrouter_api_key}',
        'Content-Type': 'application/json',
    }

    async with session.post(OPENROUTER_URL, json=payload, headers=headers) as resp:
        if resp.status >= 400:
            body = await resp.text()
            raise RuntimeError(f'OpenRouter error {resp.status}: {body}')
        data = await resp.json()

    return data['choices'][0]['message']['content']


async def split_items(list_data, verbose=False):
    """Split items joined with 'e' (and) into separate items."""
    items = extract_all_items(list_data)
    split_count = 0
    for item in items:
        parts = split_on_conjunction(item['value'])
        if len(parts) == 1:
            continue
        await og.remove_item_from_list(list_id, item['id'])
        for part in parts:
            await og.add_item_to_list(
                list_id, part, category=item['categoryId'] or 'uncategorized'
            )
        if verbose: print(f"Split {item['value']!r} -> {parts}")
        split_count += 1
    print(f'Split {split_count} item(s).')


async def capitalize_all_items(list_data, verbose=False):
    """Uppercase the first letter of every item on the list."""
    items = extract_all_items(list_data)
    changed = 0
    for item in items:
        new_value = capitalize_first(item['value'])
        if new_value == item['value']:
            continue
        await og.change_item_on_list(
            list_id, item['id'], item['categoryId'], new_value
        )
        if verbose: print(f'Capitalized {item["value"]!r} -> {new_value!r}')
        changed += 1
    print(f'Capitalized {changed} item(s).')


async def main(verbose=False):
    await og.login()

    list_data = await og.get_list_items(list_id=list_id)

    # Split items like 'Pollo e fagiolini' into separate items.
    await split_items(list_data, verbose=verbose)

    # Re-fetch so downstream logic sees the updated items.
    list_data = await og.get_list_items(list_id=list_id)

    # Capitalize the first letter of every item on the list
    # (categorized and uncategorized).
    await capitalize_all_items(list_data, verbose=verbose)

    # Re-fetch so downstream logic sees the updated values.
    list_data = await og.get_list_items(list_id=list_id)
    category_data = await og.get_category_items()

    uncategorized = extract_uncategorized_items(list_data)
    categories = extract_categories(category_data)
    category_ids = extract_category_id_map(category_data)

    if verbose: print(f'\n--------------\nUncategorized items:\n{uncategorized}\n--------------')
    if verbose: print(f'\n--------------\nCategories:\n{categories}\n--------------')

    print(f'Found {len(uncategorized)} uncategorized items and {len(categories)} categories.')

    if not uncategorized:
        print('No uncategorized items to organize.')
        return

    item_names = [item['value'] for item in uncategorized]
    async with aiohttp.ClientSession() as session:
        result = await reorganize_with_llm(session, item_names, categories)

    if verbose: print(f'\nLLM reorganization result:\n{result}')

    assignments = parse_llm_json(result)

    for item in uncategorized:
        category_name = assignments.get(item['value'])
        category_id = category_ids.get(category_name)
        if not category_id:
            print(f'Skipping {item["value"]!r}: no matching category for {category_name!r}')
            continue
        await og.change_item_on_list(list_id, item['id'], category_id, item['value'])
        print(f'Updated {item["value"]!r} -> {category_name}')


async def test_print(show='both', raw=False):
    """Log in and print the list items and/or categories.

    show: 'items', 'categories', or 'both'.
    raw: if True, print the raw JSON response beautified instead of a name list.
    """
    await og.login()

    if show in ('items', 'both'):
        list_data = await og.get_list_items(list_id=list_id)
        if raw:
            print('\n--------------\nItems (raw JSON):')
            print(json.dumps(list_data, ensure_ascii=False, indent=2))
        else:
            items = extract_items(list_data)
            print(f'\n--------------\nItems ({len(items)}):')
            for item in items:
                print(f'  - {item}')

    if show in ('categories', 'both'):
        category_data = await og.get_category_items()
        if raw:
            print('\n--------------\nCategories (raw JSON):')
            print(json.dumps(category_data, ensure_ascii=False, indent=2))
        else:
            categories = extract_categories(category_data)
            print(f'\n--------------\nCategories ({len(categories)}):')
            for category in categories:
                print(f'  - {category}')


if __name__ == '__main__':
    # asyncio.run(test_print(raw=True))
    asyncio.run(main())