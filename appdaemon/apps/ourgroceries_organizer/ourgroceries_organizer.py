"""AppDaemon app: auto-categorize an OurGroceries list using an LLM.

Drop this file in <appdaemon>/apps/ourgroceries_organizer/ and add the
matching entry to apps.yaml (see the sibling apps.yaml snippet).

Requires the `ourgroceries` python package. Add it to the AppDaemon add-on
configuration under `python_packages` (aiohttp ships with AppDaemon):

    python_packages:
      - ourgroceries
"""
import json

import aiohttp
from ourgroceries import OurGroceries

import adbase as ad

OPENROUTER_URL = 'https://openrouter.ai/api/v1/chat/completions'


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


class OurGroceriesOrganizer(ad.ADBase):
    """Periodically assign uncategorized OurGroceries items to categories."""

    def initialize(self):
        self.adapi = self.get_ad_api()

        # Config (from apps.yaml)
        self.username = self.args['og_username']
        self.password = self.args['og_password']
        self.list_id = self.args.get('og_list_id', '')
        self.openrouter_api_key = self.args['openrouter_api_key']
        self.openrouter_model = self.args.get(
            'openrouter_model', 'mistralai/mistral-medium-3.1'
        )
        run_time = self.args.get('run_time')
        trigger_entity = self.args.get('trigger_entity')

        self.og = OurGroceries(self.username, self.password)

        # Run once a day at the configured time. If run_time is not set in
        # apps.yaml, no daily schedule is registered.
        if run_time:
            self.adapi.run_daily(self.run_organize, run_time)
            self.adapi.log(f'Scheduled daily organize at {run_time}')
        else:
            self.adapi.log('No run_time configured; daily schedule disabled.')

        # Run when a Home Assistant input_button is pressed.
        if trigger_entity:
            self.adapi.listen_state(self.on_button_press, trigger_entity)
            self.adapi.log(f'Listening for presses on {trigger_entity}')

        # Also expose a service so you can trigger it manually / from HA.
        self.adapi.register_service(
            'ourgroceries/organize', self.service_organize
        )

    async def on_button_press(self, entity, attribute, old, new, kwargs):
        # An input_button press updates its state to a new timestamp.
        await self.organize()

    async def service_organize(self, namespace, domain, service, kwargs):
        await self.organize()

    async def run_organize(self, kwargs):
        await self.organize()

    async def capitalize_all_items(self, list_data):
        """Uppercase the first letter of every item on the list."""
        items = extract_all_items(list_data)
        changed = 0
        for item in items:
            new_value = capitalize_first(item['value'])
            if new_value == item['value']:
                continue
            await self.og.change_item_on_list(
                self.list_id, item['id'], item['categoryId'], new_value
            )
            self.adapi.log(f'Capitalized {item["value"]!r} -> {new_value!r}')
            changed += 1
        self.adapi.log(f'Capitalized {changed} item(s).')

    async def reorganize_with_llm(self, session, items, categories):
        """Ask an LLM via OpenRouter to assign each item to a category."""
        prompt = (
            'You are organizing a grocery shopping list.\n'
            'Assign each item to exactly one of the available categories.\n\n'
            f'Available categories:\n{json.dumps(categories, ensure_ascii=False, indent=2)}\n\n'
            f'Items to organize:\n{json.dumps(items, ensure_ascii=False, indent=2)}\n\n'
            'Respond ONLY with a JSON object mapping each item to a category '
            'from the available categories list.'
        )

        payload = {
            'model': self.openrouter_model,
            'messages': [{'role': 'user', 'content': prompt}],
        }
        headers = {
            'Authorization': f'Bearer {self.openrouter_api_key}',
            'Content-Type': 'application/json',
        }

        async with session.post(OPENROUTER_URL, json=payload, headers=headers) as resp:
            if resp.status >= 400:
                body = await resp.text()
                raise RuntimeError(f'OpenRouter error {resp.status}: {body}')
            data = await resp.json()

        return data['choices'][0]['message']['content']

    async def organize(self):
        try:
            await self.og.login()

            list_data = await self.og.get_list_items(list_id=self.list_id)

            # Capitalize the first letter of every item on the list
            # (categorized and uncategorized).
            await self.capitalize_all_items(list_data)

            # Re-fetch so downstream logic sees the updated values.
            list_data = await self.og.get_list_items(list_id=self.list_id)
            category_data = await self.og.get_category_items()

            uncategorized = extract_uncategorized_items(list_data)
            categories = extract_categories(category_data)
            category_ids = extract_category_id_map(category_data)

            self.adapi.log(
                f'Found {len(uncategorized)} uncategorized items '
                f'and {len(categories)} categories.'
            )

            if not uncategorized:
                self.adapi.log('No uncategorized items to organize.')
                return

            item_names = [item['value'] for item in uncategorized]
            async with aiohttp.ClientSession() as session:
                result = await self.reorganize_with_llm(
                    session, item_names, categories
                )

            assignments = parse_llm_json(result)

            for item in uncategorized:
                category_name = assignments.get(item['value'])
                category_id = category_ids.get(category_name)
                if not category_id:
                    self.adapi.log(
                        f'Skipping {item["value"]!r}: no matching category '
                        f'for {category_name!r}',
                        level='WARNING',
                    )
                    continue
                await self.og.change_item_on_list(
                    self.list_id, item['id'], category_id, item['value']
                )
                self.adapi.log(f'Updated {item["value"]!r} -> {category_name}')
        except Exception as err:  # noqa: BLE001 - log and keep the app alive
            self.adapi.log(f'Organize failed: {err}', level='ERROR')
