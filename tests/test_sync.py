import hashlib
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from mailchimp_write import sync


class SyncPureFunctionTests(unittest.TestCase):
    def setUp(self):
        self.audience_data = {
            'Options': {
                'Younger Member': 'Young',
                'Interested in events for small boats': 'Small Boats',
            },
            'Family Member': {'Primary': 'Primary'},
            'Contact Method': {'Email': 'Email'},
            'Payment Method': {'BACS': 'BACS Interest'},
            'Area': {'BC': 'Bristol Channel Interest'},
            'Membership Type': {'Single': 'Single Interest'},
            'Status': {'Active': 'Active Status'},
        }
        self.member = {
            'Year Joined': '2020',
            'Interest Areas': ['BC'],
            'Area': 'NE',
            'Membership Type': 'Single',
            'Status': 'Active',
            'Payment Method': 'BACS',
            'Younger Member': False,
            'Trailer': True,
            'Primary': True,
            'Email': 'person@example.com',
            'Salutation': 'Mx',
            'Firstname': ' Pat ',
            'Lastname': ' Smith ',
            'Member Number': '42',
            'Reason For Joining': None,
            'ID': '123',
            'GDPR': True,
        }

    def test_area_map_returns_known_area_names(self):
        self.assertEqual(sync.AreaMap('BC'), 'Bristol Channel')
        self.assertEqual(sync.AreaMap('OS'), 'Rest of World')

    def test_add_joined_handles_empty_none_and_year_values(self):
        merge_fields = {}
        sync.add_joined(merge_fields, {'Year Joined': ''})
        self.assertEqual(merge_fields['JOINED'], '')

        sync.add_joined(merge_fields, {'Year Joined': None})
        self.assertEqual(merge_fields['JOINED'], '')

        sync.add_joined(merge_fields, {'Year Joined': 2024})
        self.assertEqual(merge_fields['JOINED'], '2024-01-01')

    def test_add_area_combines_list_and_primary_area(self):
        interests = {}
        sync.add_area(interests, self.member, self.audience_data)
        self.assertEqual(interests, {
            'Bristol Channel Interest': False,
        })

    def test_add_area_handles_comma_separated_interests(self):
        member = dict(self.member)
        member['Interest Areas'] = 'BC,DB'
        interests = {}

        audience_data = dict(self.audience_data)
        audience_data['Area'] = {
            'BC': 'Bristol Channel',
            'DB': 'Dublin Bay',
            'NE': 'North East',
        }

        sync.add_area(interests, member, audience_data)
        self.assertEqual(interests, {
            'Bristol Channel': False,
            'Dublin Bay': False,
            'North East': True,
        })

    def test_add_membership_types_defaults_missing_type_to_single(self):
        interests = {}
        member = dict(self.member)
        member['Membership Type'] = None
        sync.add_membership_types(interests, member, self.audience_data)
        self.assertEqual(interests, {'Single Interest': True})

    def test_bool_to_mailchimp_bool(self):
        self.assertEqual(sync.boolToMailchimpBool(True), '1')
        self.assertEqual(sync.boolToMailchimpBool(False), '0')

    def test_build_data_returns_mailchimp_payload(self):
        data = sync.build_data(self.member, self.audience_data)

        self.assertEqual(data['status'], 'subscribed')
        self.assertEqual(data['merge_fields']['FNAME'], 'Pat')
        self.assertEqual(data['merge_fields']['LNAME'], 'Smith')
        self.assertEqual(data['merge_fields']['MEMBER'], 42)
        self.assertEqual(data['merge_fields']['GOLD'], 123)
        self.assertEqual(data['merge_fields']['GDPR'], '1')
        self.assertEqual(data['merge_fields']['REASON'], '')
        self.assertEqual(data['merge_fields']['JOINED'], '2020-01-01')

    def test_mc_key_matches_mailchimp_md5(self):
        expected = hashlib.md5(b'person@example.com').hexdigest()
        self.assertEqual(sync.mc_key('  PERSON@EXAMPLE.COM  '), expected)

    def test_same_returns_only_different_keys(self):
        old = {'NAME': 'Old', 'REMOVE': 'value'}
        new = {'NAME': 'New', 'ADD': 'value'}

        self.assertEqual(sync.same(old, new), {
            'NAME': 'New',
            'REMOVE': '',
            'ADD': 'value',
        })

    def test_same_permissions_detects_changed_permission(self):
        old = [{'marketing_permission_id': 'one', 'enabled': True}]
        new = [{'marketing_permission_id': 'one', 'enabled': False}]
        self.assertEqual(sync.same_permissions(old, new), (
            False,
            {'old': old, 'new': new},
        ))

    def test_has_changed_ignores_address_and_joined_fields(self):
        old = {
            'merge_fields': {'FNAME': 'Pat', 'ADDRESS': {'city': 'Old'}},
            'interests': {'Group': True},
        }
        new = {
            'merge_fields': {'FNAME': 'Pat', 'ADDRESS': {'city': 'New'}},
            'interests': {'Group': True},
        }
        old['merge_fields']['JOINED'] = '2020-01-01'
        new['merge_fields']['JOINED'] = '2021-01-01'

        self.assertEqual(sync.has_changed(old, new), (False, None))

    def test_has_changed_reports_interest_difference(self):
        old = {'merge_fields': {'FNAME': 'Pat'}, 'interests': {'Group': True}}
        new = {'merge_fields': {'FNAME': 'Pat'}, 'interests': {'Group': False}}

        changed, changes = sync.has_changed(old, new)
        self.assertTrue(changed)
        self.assertEqual(changes, {'Group': False})


class SyncClientFunctionTests(unittest.TestCase):
    def test_search_returns_full_search_members(self):
        client = SimpleNamespace()
        client.searchMembers = SimpleNamespace(
            search=MagicMock(return_value={'full_search': {'members': [{'id': '1'}]}})
        )

        result = sync.search(client, 'list-id', 'Pat Smith')
        self.assertEqual(result, [{'id': '1'}])
        client.searchMembers.search.assert_called_once_with('Pat Smith', list_id='list-id')

    def test_entries_for_member_filters_gold_id(self):
        client = MagicMock()
        member = {'Firstname': 'Pat', 'Lastname': 'Smith', 'ID': '123'}

        with patch.object(sync, 'search', return_value=[
            {'merge_fields': {'GOLD': 123}, 'email_address': 'pat@example.com'},
            {'merge_fields': {'GOLD': 999}, 'email_address': 'other@example.com'},
        ]):
            result = sync.entries_for_member(client, 'list-id', member)

        self.assertEqual(result, [
            {'merge_fields': {'GOLD': 123}, 'email_address': 'pat@example.com'},
        ])

    def test_update_if_changed_skips_update_when_equal(self):
        member = {'ID': '123'}
        old = {'merge_fields': {}, 'interests': {}}
        data = {'merge_fields': {}, 'interests': {}}

        with patch.object(sync, 'build_data', return_value=data), \
             patch.object(sync, 'update_changed') as update_changed:
            sync.update_if_changed(MagicMock(), 'list-id', 'pat@example.com', member, old, {})

        update_changed.assert_not_called()

    def test_update_if_changed_updates_changed_member(self):
        member = {'ID': '123'}
        old = {'merge_fields': {'FNAME': 'Old'}, 'interests': {}}
        data = {'merge_fields': {'FNAME': 'New'}, 'interests': {}}

        with patch.object(sync, 'build_data', return_value=data), \
             patch.object(sync, 'update_changed') as update_changed:
            sync.update_if_changed(MagicMock(), 'list-id', 'pat@example.com', member, old, {})

        update_changed.assert_called_once()

    def test_crud_adds_missing_active_member(self):
        client = MagicMock()
        client.lists.get_list_member.return_value = {'status': 'missing'}
        member = {
            'ID': '123',
            'Email': ' PAT@EXAMPLE.COM ',
            'Status': 'Active',
        }

        with patch.object(sync, 'get_audience_data', return_value={'audience': True}), \
             patch.object(sync, 'add') as add, \
             patch.object(sync, 'delete_old_email') as delete_old_email:
            sync.crud(client, 'list-id', member)

        add.assert_called_once_with(
            client,
            'list-id',
            'pat@example.com',
            member,
            {'audience': True},
        )
        delete_old_email.assert_called_once()

    def test_getlistid_returns_matching_list_id(self):
        client = MagicMock()
        client.lists.get_all_lists.return_value = {
            'lists': [
                {'name': 'Other', 'id': 'other-id'},
                {'name': 'Members', 'id': 'members-id'},
            ]
        }
        self.assertEqual(sync.getlistid(client, 'Members'), 'members-id')


if __name__ == '__main__':
    unittest.main()
