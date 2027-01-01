import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import MagicMock, patch

from mailchimp_marketing.api_client import ApiClientError
from mailchimp_write import addresses
from mailchimp_write import audience_data
from mailchimp_write import lambda_function
from mailchimp_write import mailchimp
from mailchimp_write import payment
from mailchimp_write import sync


class AddressTests(unittest.TestCase):
    def member(self, **changes):
        member = {
            'Country': 'United Kingdom',
            'Address1': ' 10 ',
            'Address2': '',
            'Address3': '',
            'Town': ' Bristol ',
            'County': '',
            'Postcode': 'BS1 1AA',
        }
        member.update(changes)
        return member

    def test_tidy_and_address(self):
        self.assertEqual(addresses.tidy(' 10  High   Street '), '10 High Street')
        self.assertEqual(addresses.tidy(123), '123')

        result = addresses.address(self.member(Address2='Flat 2'))
        self.assertEqual(result['addr1'], '10, Flat 2')
        self.assertEqual(result['city'], 'Bristol')
        self.assertEqual(result['country'], 'GB')

    def test_country_formats(self):
        self.assertEqual(addresses.country(self.member(Country='')), 'GB')
        self.assertEqual(addresses.country(self.member(Country='US')), 'US')
        self.assertEqual(addresses.country(self.member(Country='USA')), 'US')
        self.assertEqual(addresses.country(self.member(Country='Ireland')), 'IE')

    def test_address_special_country_formats(self):
        france = addresses.address(self.member(
            Country='France',
            Postcode='',
            Address2='75001 Paris',
            Town='75002 Lyon',
        ))
        self.assertEqual(france['zip'], '75002')
        self.assertEqual(france['city'], 'Lyon')

        usa = addresses.address(self.member(
            Country='USA',
            County='',
            Postcode='CA 90210',
        ))
        self.assertEqual(usa['state'], 'CA')
        self.assertEqual(usa['zip'], '90210')

        australia = addresses.address(self.member(
            Country='Australia',
            County='',
            Postcode='NSW 2000',
        ))
        self.assertEqual(australia['state'], 'NSW')
        self.assertEqual(australia['zip'], '2000')

    def test_address1_and_empty_address(self):
        member = self.member(Address2='Flat 2', Address3='Building')
        self.assertIn('10', addresses.address1(member))
        self.assertIn('Bristol', addresses.address1(member))
        self.assertEqual(addresses.empty_address(), {
            'addr1': '',
            'addr2': '',
            'city': '',
            'state': '',
            'zip': '',
            'country': '',
        })

    def test_add_address_with_complete_address(self):
        merge_fields = {}
        addresses.add_address(merge_fields, self.member())
        self.assertIn('ADDRESS', merge_fields)

    def test_address_fallbacks_for_netherlands_eire_and_country_lookup(self):
        dutch = addresses.address(self.member(
            Country='Netherlands',
            Postcode='',
            Address2='',
            Address3=' 1234 AB ',
        ))
        self.assertEqual(dutch['zip'], '1234 AB')

        eire = addresses.address(self.member(
            Country='Eire',
            Postcode='',
            Town='Dublin 4',
        ))
        self.assertEqual(eire['zip'], 'D04')

        merge_fields = {}
        incomplete = self.member(Address1='', Town='', Postcode='')
        addresses.add_address(merge_fields, incomplete)
        self.assertIn('ADDRESS', merge_fields)

    def test_country_lookup_by_name(self):
        self.assertEqual(addresses.country(self.member(Country='Germany')), 'DE')

    def test_country_lookup_formats_and_fuzzy_match(self):
        self.assertEqual(addresses.country(self.member(Country='us')), 'US')
        self.assertEqual(addresses.country(self.member(Country='gbr')), 'GB')
        with patch.object(
            addresses.difflib,
            'get_close_matches',
            return_value=['UNITED KINGDOM OF GREAT BRITAIN AND NORTHERN IRELAND'],
        ):
            self.assertEqual(addresses.country(self.member(Country='United Kingdm')), 'GB')

    def test_address_special_country_formats(self):
        france = self.member(Country='France', Postcode='', Address2='75001 Paris', Town='75002 Paris')
        france_address = addresses.address(france)
        self.assertEqual(france_address['zip'], '75002')
        self.assertEqual(addresses.address(france)['city'], 'Paris')

        usa = self.member(Country='USA', Postcode='CA 90210')
        usa_address = addresses.address(usa)
        self.assertEqual(usa_address['state'], 'CA')
        self.assertEqual(usa_address['zip'], '90210')
        numeric_usa = addresses.address(self.member(Country='USA', Postcode='90210'))
        self.assertEqual(numeric_usa['zip'], '90210')

        australia = addresses.address(self.member(Country='Australia', Postcode='NSW 2000'))
        self.assertEqual(australia['state'], 'NSW')
        self.assertEqual(australia['zip'], '2000')

        netherlands_address3 = addresses.address(self.member(Country='Netherlands', Postcode='', Address3='1234 AB'))
        self.assertEqual(netherlands_address3['zip'], '1234 AB')
        netherlands_address2 = addresses.address(self.member(Country='Netherlands', Postcode='', Address2='5678 CD'))
        self.assertEqual(netherlands_address2['zip'], '5678 CD')

        eire_non_numeric = addresses.address(self.member(Country='Eire', Postcode='', Town='Cork'))
        self.assertEqual(eire_non_numeric['country'], 'IE')

    def test_address1_and_add_address_fallbacks(self):
        member = self.member(Address1='', Address2='', Town='', Postcode='', Country='United Kingdm')
        self.assertEqual(addresses.address1(member), 'GB')

        complete = self.member(Address1='10 Main Street', Town='Bristol', Postcode='BS1')
        merge_fields = {}
        addresses.add_address(merge_fields, complete)
        self.assertIn('ADDRESS', merge_fields)

        incomplete = self.member(Address1='', Town='', Postcode='')
        merge_fields = {}
        with redirect_stdout(StringIO()):
            addresses.add_address(merge_fields, incomplete)
        self.assertEqual(merge_fields['ADDRESS'], addresses.address1(incomplete))


class PaymentTests(unittest.TestCase):
    def test_payment_method_is_set_and_missing_is_reported(self):
        interests = {}
        audience = {'Payment Method': {'BACS': 'Direct Debit', 'Card': 'Card'}}

        payment.add_payment_methods(interests, {'payment_method': 'BACS'}, audience)
        self.assertEqual(interests, {
            'Direct Debit': True,
            'Card': False,
        })

        payment.add_payment_methods(interests, {'payment_method': 'GoCardless'}, audience)
        self.assertEqual(interests, {
            'Direct Debit': False,
            'Card': False,
        })

class AudienceDataTests(unittest.TestCase):
    def test_get_audience_data_collects_categories_and_interests(self):
        client = MagicMock()
        client.lists.get_list_interest_categories.return_value = {
            'categories': [{'title': 'Status', 'id': 'status-id'}]
        }
        client.lists.list_interest_category_interests.return_value = {
            'interests': [{'name': 'Active', 'id': 'active-id'}]
        }

        result = audience_data.get_audience_data(
            client,
            'list-id',
            {'Status': 'Active'},
        )

        self.assertEqual(result['Status'], {'Active': 'active-id'})
        self.assertEqual(result['categories'], {'Status': 'status-id'})

    def test_add_new_values_creates_missing_interest(self):
        client = MagicMock()
        client.lists.get_list_interest_categories.return_value = {
            'categories': [{'title': 'Status', 'id': 'status-id'}]
        }
        client.lists.list_interest_category_interests.return_value = {
            'interests': [{'name': 'Left OGA', 'id': 'left-id'}]
        }

        audience_data.add_new_values(
            client,
            'list-id',
            {'Status': 'Active'},
        )

        client.lists.create_interest_category_interest.assert_called_once_with(
            'list-id',
            'status-id',
            {'name': 'Active'},
        )

class LambdaAndMailchimpTests(unittest.TestCase):
    def test_map_member_field_maps_special_and_generic_names(self):
        self.assertEqual(mailchimp.mapMemberField('interests'), 'Interest Areas')
        self.assertEqual(mailchimp.mapMemberField('membership'), 'Member Number')
        self.assertEqual(mailchimp.mapMemberField('payment'), 'Payment Method')
        self.assertEqual(mailchimp.mapMemberField('ID'), 'ID')
        self.assertEqual(mailchimp.mapMemberField('GDPR'), 'GDPR')
        self.assertEqual(mailchimp.mapMemberField('year_joined'), 'Year Joined')

    def test_map_member_fields_raw_preserves_values(self):
        record = {
            'ID': '123',
            'GDPR': True,
            'Year Joined': 2024,
            'Trailer': False,
            'Interest Areas': ['DB', 'SC'],
            'Member Number': 5004,
            'Payment Method': 'BACS', 
        }

        self.assertEqual(mailchimp.mapMemberFields(record), {
            'ID': '123',
            'GDPR': True,
            'Year Joined': 2024,
            'Trailer': False,
            'Interest Areas': ['DB', 'SC'],
            'Member Number': 5004,
            'Payment Method': 'BACS', 
        })

    def test_map_member_fields_cooked_preserves_values(self):
        record = {
            'ID': '123',
            'GDPR': True,
            'year_joined': 2024,
            'smallboats': False,
            'interests': ['DB', 'SC'], 
            'membership': 5004,
            'payment': 'BACS', 
        }

        self.assertEqual(mailchimp.mapMemberFields(record), {
            'ID': '123',
            'GDPR': True,
            'Year Joined': 2024,
            'Smallboats': False,
            'Interest Areas': ['DB', 'SC'],
            'Member Number': 5004,
            'Payment Method': 'BACS', 
        })

    def test_update_mailchimp_configures_client_and_dispatches_add_and_change(self):
        record = {'ID': '123', 'email': 'pat@example.com'}
        mapped_record = {'ID': '123', 'Email': 'pat@example.Com'}
        client = MagicMock()

        for action in ('added', 'changed'):
            with self.subTest(action=action), \
                 patch.dict('os.environ', {
                     'API_KEY': 'key',
                     'SERVER': 'us10',
                     'AUDIENCE': 'Members',
                 }), patch.object(mailchimp, 'mapMemberFields', return_value=mapped_record), \
                 patch.object(mailchimp, 'get_client', return_value=client), \
                 patch.object(mailchimp, 'getlistid', return_value='list-id'), \
                 patch.object(mailchimp, 'crud') as crud:
                mailchimp.update_mailchimp(action, record)

            client.set_config.assert_called_with({
                'api_key': 'key',
                'server': 'us10',
            })
            crud.assert_called_once_with(client, 'list-id', mapped_record)

    def test_update_mailchimp_dispatches_delete_and_audit(self):
        record = {'id': '123'}
        mapped_record = {'ID': '123'}
        client = MagicMock()

        with patch.dict('os.environ', {
            'API_KEY': 'key',
            'SERVER': 'us10',
            'AUDIENCE': 'Members',
        }), patch.object(mailchimp, 'mapMemberFields', return_value=mapped_record), \
           patch.object(mailchimp, 'get_client', return_value=client), \
           patch.object(mailchimp, 'getlistid', return_value='list-id'), \
           patch.object(mailchimp, 'archive') as archive, \
           patch.object(mailchimp, 'audit') as audit:
            mailchimp.update_mailchimp('deleted', record)
            mailchimp.update_mailchimp('audit', record)

        archive.assert_called_once_with(client, 'list-id', mapped_record)
        audit.assert_called_once_with(client, 'list-id', mapped_record)

    def test_update_mailchimp_unknown_action_prints_action_and_record(self):
        record = {'ID': '123'}
        client = MagicMock()
        output = StringIO()

        with patch.dict('os.environ', {
            'API_KEY': 'key',
            'SERVER': 'us10',
            'AUDIENCE': 'Members',
        }), patch.object(mailchimp, 'get_client', return_value=client), \
           patch.object(mailchimp, 'getlistid', return_value='list-id'), \
           redirect_stdout(output):
            mailchimp.update_mailchimp('unknown', record)

        self.assertEqual(output.getvalue(), 'unknown {"ID": "123"}\n')

    def test_lambda_update_dispatches_insert_modify_remove_and_unknown_actions(self):
        message = {'eventName': 'INSERT', 'newImage': {'ID': '123'}}
        event = {'Records': [{'body': json.dumps(message)}]}

        with patch.object(lambda_function, 'update_mailchimp') as update_mailchimp:
            lambda_function.update('INSERT', None, {'ID': '123'})
            lambda_function.update('MODIFY', {'ID': '123'}, {'ID': '123'})
            lambda_function.update('REMOVE', {'ID': '123'}, None)
            lambda_function.update('OTHER', None, None)
            lambda_function.lambda_handler(event, None)

        self.assertGreaterEqual(update_mailchimp.call_count, 3)

class AdditionalSyncTests(unittest.TestCase):
    def test_delete_uses_md5_key(self):
        client = MagicMock()
        sync.delete(client, 'list-id', ' Person@Example.com ')
        client.lists.delete_list_member.assert_called_once_with(
            'list-id',
            sync.mc_key('Person@Example.com'),
        )

    def test_add_statuses_uses_not_paid_for_missing_status(self):
        interests = {}
        member = {'status': 'Unknown', 'membership_type': None}
        audience = {'Status': {'Not Paid': 'Not Paid Interest', 'Active': 'Active Interest'}}
        sync.add_statuses(interests, member, audience)
        self.assertEqual(interests, {
            'Not Paid Interest': True,
            'Active Interest': False,
        })

    def test_archive_handles_missing_at_symbol(self):
        client = MagicMock()
        sync.archive(client, 'list-id', {'ID': '123', 'email': 'invalid'})
        client.lists.delete_list_member.assert_called_once_with(
            'list-id',
            sync.mc_key('invalid'),
        )

    def test_search_handles_api_error(self):
        client = MagicMock()
        client.searchMembers.search.side_effect = ApiClientError(
            json.dumps({'title': 'Not Found'})
        )
        self.assertEqual(sync.search(client, 'list-id', 'Pat Smith'), [])

    def test_delete_old_email_removes_other_matches(self):
        member = {'ID': '123'}
        matches = [
            {'email_address': 'old@example.com', 'merge_fields': {'GOLD': 123}},
            {'email_address': 'keep@example.com', 'merge_fields': {'GOLD': 123}},
        ]

        with patch.object(sync, 'entries_for_member', return_value=matches), \
             patch.object(sync, 'delete') as delete:
            sync.delete_old_email(MagicMock(), 'list-id', 'keep@example.com', member)

        delete.assert_called_once()
        self.assertEqual(delete.call_args.args[2], 'old@example.com')

    def test_add_calls_mailchimp_with_payload(self):
        client = MagicMock()
        member = {'ID': '123', 'Email': 'pat@example.com'}

        with patch.object(sync, 'build_data', return_value={
            'merge_fields': {'ADDRESS': {'city': 'Bristol'}},
        }), patch.object(sync, 'delete', create=True):
            sync.add(client, 'list-id', 'pat@example.com', member, {})

        client.lists.add_list_member.assert_called_once()

    def test_add_retries_invalid_resource_without_address(self):
        client = MagicMock()
        invalid = json.dumps({
            'title': 'Invalid Resource',
            'detail': 'Bad address',
            'errors': ['ADDRESS'],
        })
        client.lists.add_list_member.side_effect = [
            ApiClientError(invalid),
            {'id': 'member-id'},
        ]
        member = {'ID': '123', 'Email': 'pat@example.com'}

        with patch.object(sync, 'build_data', return_value={
            'merge_fields': {'ADDRESS': {'city': 'Bristol'}},
        }):
            sync.add(client, 'list-id', 'pat@example.com', member, {})

        self.assertEqual(client.lists.add_list_member.call_count, 2)
        retry_payload = client.lists.add_list_member.call_args.args[1]
        self.assertNotIn('ADDRESS', retry_payload['merge_fields'])

    def test_add_handles_resource_not_found_and_compliance(self):
        member = {'ID': '123', 'Email': 'pat@example.com'}
        for title in ('Resource Not Found', 'Member In Compliance State'):
            client = MagicMock()
            client.lists.add_list_member.side_effect = ApiClientError(
                json.dumps({'title': title, 'detail': 'Details'})
            )
            with patch.object(sync, 'build_data', return_value={
                'merge_fields': {'ADDRESS': {}},
            }):
                sync.add(client, 'list-id', 'pat@example.com', member, {})

    def test_update_changed_success_and_address_retry(self):
        client = MagicMock()
        member = {'ID': '123'}
        data = {'merge_fields': {'ADDRESS': {'city': 'Bristol'}}}
        sync.update_changed(client, 'list-id', 'pat@example.com', member, data, {})
        client.lists.set_list_member.assert_called_once()

        client.reset_mock()
        invalid = json.dumps({'title': 'Invalid Resource'})
        client.lists.set_list_member.side_effect = [
            ApiClientError(invalid),
            {'id': 'member-id'},
        ]
        data = {'merge_fields': {'ADDRESS': {'city': 'Bristol'}}}
        sync.update_changed(client, 'list-id', 'pat@example.com', member, data, {})
        self.assertEqual(client.lists.set_list_member.call_count, 2)

    def test_update_changed_handles_not_found_and_compliance(self):
        member = {'ID': '123'}
        for title in ('Resource Not Found', 'Member In Compliance State'):
            client = MagicMock()
            client.lists.set_list_member.side_effect = ApiClientError(
                json.dumps({'title': title, 'detail': 'Details'})
            )
            sync.update_changed(
                client,
                'list-id',
                'pat@example.com',
                member,
                {'merge_fields': {}},
                {},
            )

    def test_crud_archives_missing_or_left_member(self):
        member = {'ID': '123', 'email': 'pat@example.com', 'status': 'Deceased'}
        client = MagicMock()
        client.lists.get_list_member.return_value = {'status': 'missing'}

        with patch.object(sync, 'get_audience_data', return_value={}), \
             patch.object(sync, 'archive') as archive, \
             patch.object(sync, 'delete_old_email'):
            sync.crud(client, 'list-id', member)

        archive.assert_called_once()

    def test_crud_updates_existing_member(self):
        member = {'ID': '123', 'email': 'pat@example.com', 'status': 'Active'}
        client = MagicMock()
        client.lists.get_list_member.return_value = {
            'status': 'subscribed',
            'merge_fields': {},
            'interests': {},
        }

        with patch.object(sync, 'get_audience_data', return_value={}), \
             patch.object(sync, 'update_if_changed') as update_if_changed, \
             patch.object(sync, 'delete_old_email'):
            sync.crud(client, 'list-id', member)

        update_if_changed.assert_called_once()

    def test_crud_archives_existing_left_member(self):
        member = {'ID': '123', 'email': 'pat@example.com', 'status': 'Left OGA'}
        client = MagicMock()
        client.lists.get_list_member.return_value = {'status': 'subscribed'}

        with patch.object(sync, 'get_audience_data', return_value={}), \
             patch.object(sync, 'archive') as archive, \
             patch.object(sync, 'delete_old_email'):
            sync.crud(client, 'list-id', member)

        archive.assert_called_once()

    def test_audit_missing_archived_and_out_of_sync(self):
        member = {'ID': '123', 'email': 'pat@example.com', 'status': 'Active'}
        client = MagicMock()
        client.lists.get_list_member.return_value = {'status': 'archived'}

        with patch.object(sync, 'get_audience_data', return_value={}):
            sync.audit(client, 'list-id', member)

        client.lists.get_list_member.return_value = {
            'status': 'subscribed',
            'merge_fields': {'FNAME': 'Old'},
            'interests': {},
        }
        with patch.object(sync, 'get_audience_data', return_value={}), \
             patch.object(sync, 'build_data', return_value={
                 'merge_fields': {'FNAME': 'New'},
                 'interests': {},
             }), patch.object(sync, 'update_changed') as update_changed:
            sync.audit(client, 'list-id', member, fix=True)

        update_changed.assert_called_once()


class RemainingCoverageTests(unittest.TestCase):
    def test_audience_data_api_errors_and_create_error(self):
        outer = MagicMock()
        outer.lists.get_list_interest_categories.side_effect = ApiClientError(
            json.dumps({'title': 'Categories Failed'})
        )
        with patch.object(audience_data, 'add_new_values'):
            output = StringIO()
            with redirect_stdout(output):
                result = audience_data.get_audience_data(outer, 'list-id', {})
        self.assertEqual(result, {})
        self.assertIn('Categories Failed', output.getvalue())

        inner = MagicMock()
        inner.lists.get_list_interest_categories.return_value = {
            'categories': [{'title': 'Status', 'id': 'status-id'}]
        }
        inner.lists.list_interest_category_interests.side_effect = ApiClientError(
            json.dumps({'title': 'Interests Failed'})
        )
        with patch.object(audience_data, 'add_new_values'):
            output = StringIO()
            with redirect_stdout(output):
                result = audience_data.get_audience_data(inner, 'list-id', {})
        self.assertIn('Interests Failed', output.getvalue())

        create_error = MagicMock()
        create_error.lists.get_list_interest_categories.return_value = {
            'categories': [{'title': 'Status', 'id': 'status-id'}]
        }
        create_error.lists.list_interest_category_interests.return_value = {
            'interests': []
        }
        create_error.lists.create_interest_category_interest.side_effect = ApiClientError(
            json.dumps({'title': 'Create Failed'})
        )
        output = StringIO()
        with redirect_stdout(output):
            audience_data.add_new_values(
                create_error,
                'list-id',
                {'Status': 'Active', 'Ignored': ''},
            )
        self.assertIn('Create Failed', output.getvalue())

        empty_value_client = MagicMock()
        empty_value_client.lists.get_list_interest_categories.return_value = {
            'categories': [{'title': 'Status', 'id': 'status-id'}]
        }
        audience_data.add_new_values(
            empty_value_client,
            'list-id',
            {'Status': ''},
        )

    def test_address_zip_and_empty_values(self):
        member = {
            'Country': 'USA',
            'Address1': '',
            'Address2': '',
            'Address3': '',
            'Town': '',
            'County': '',
            'Postcode': '90210',
        }
        merge_fields = {}
        with redirect_stdout(StringIO()):
            addresses.add_address(merge_fields, member)
        self.assertEqual(merge_fields['ADDRESS'], '90210')
        self.assertEqual(addresses.empty_address(), {
            'addr1': '',
            'addr2': '',
            'city': '',
            'state': '',
            'zip': '',
            'country': '',
        })

    def test_sync_additional_pure_branches(self):
        self.assertEqual(sync.boolToMailchimpBool(False), '0')
        with patch.object(sync.MailchimpMarketing, 'Client', return_value='client'):
            self.assertEqual(sync.get_client(), 'client')
        sync.add_area({}, {'interests': [], 'area': 'NE'}, {})
        sync.add_area({}, {'interests': '', 'area': 'NE'}, {'Area': {}})

        sync.add_membership_types(
            {},
            {'membership_type': ''},
            {'Membership Type': {'Single': 'Single Interest'}},
        )

        interests = {}
        sync.add_statuses(
            interests,
            {'status': 'Deceased', 'membership_type': None},
            {'Status': {'Active': 'Active Interest'}},
        )
        self.assertEqual(interests, {})

        interests = {}
        sync.add_statuses(
            interests,
            {'status': 'Active', 'membership_type': None},
            {'Status': {'Not Paid': 'Not Paid Interest'}},
        )
        self.assertEqual(interests, {'Not Paid Interest': True})

        empty_membership_status = {}
        sync.add_statuses(
            empty_membership_status,
            {'status': 'Active', 'membership_type': ''},
            {'Status': {'Not Paid': 'Not Paid Interest'}},
        )
        self.assertEqual(empty_membership_status, {'Not Paid Interest': True})

    def test_sync_helpers_and_errors(self):
        self.assertEqual(sync.same({'A': 1}, {'A': 2}), {'A': 2})
        self.assertEqual(sync.same({'A': 1}, {'A': 1}), {})
        self.assertEqual(
            sync.same_permissions(
                [{'marketing_permission_id': '1', 'enabled': True}],
                [{'marketing_permission_id': '1', 'enabled': False}],
            ),
            (False, {
                'old': [{'marketing_permission_id': '1', 'enabled': True}],
                'new': [{'marketing_permission_id': '1', 'enabled': False}],
            }),
        )
        self.assertEqual(sync.same_permissions([], []), (True, None))
        self.assertFalse(sync.has_changed(
            {'merge_fields': {'A': 1}, 'interests': {'I': True}},
            {'merge_fields': {'A': 1}, 'interests': {'I': True}},
        )[0])

        client = MagicMock()
        client.searchMembers.search.side_effect = ApiClientError('not json')
        with redirect_stdout(StringIO()):
            self.assertEqual(sync.search(client, 'list-id', 'Pat'), [])

        client = MagicMock()
        client.lists.delete_list_member.side_effect = ApiClientError(
            json.dumps({'title': 'Delete Failed'})
        )
        with redirect_stdout(StringIO()):
            sync.delete(client, 'list-id', 'pat@example.com')

    def test_sync_entries_add_update_and_archive_branches(self):
        client = MagicMock()
        client.searchMembers.search.return_value = {
            'full_search': {
                'members': [{
                    'merge_fields': {'GOLD': 123},
                    'email_address': 'pat@example.com',
                }]
            }
        }
        member = {'ID': '123', 'firstname': 'Pat', 'lastname': 'Smith'}
        self.assertEqual(len(sync.entries_for_member(client, 'list-id', member)), 1)

        client = MagicMock()
        client.lists.add_list_member.side_effect = [
            ApiClientError(json.dumps({
                'title': 'Invalid Resource',
                'errors': ['ADDRESS'],
            })),
            ApiClientError(json.dumps({'title': 'Retry Failed', 'detail': 'Bad'})),
        ]
        data_member = {
            'ID': '123',
            'lastname': 'Smith',
            'email': 'pat@example.com',
        }
        with patch.object(sync, 'build_data', return_value={
            'merge_fields': {'ADDRESS': '123 Main St'},
        }), redirect_stdout(StringIO()):
            sync.add(client, 'list-id', 'pat@example.com', data_member, {})

        client = MagicMock()
        client.lists.add_list_member.side_effect = ApiClientError(
            json.dumps({'title': 'Other Failure', 'detail': 'Bad'})
        )
        with patch.object(sync, 'build_data', return_value={'merge_fields': {}}), \
             redirect_stdout(StringIO()):
            sync.add(client, 'list-id', 'pat@example.com', data_member, {})

        client = MagicMock()
        client.lists.set_list_member.side_effect = ApiClientError('not json')
        with redirect_stdout(StringIO()):
            sync.update_changed(
                client,
                'list-id',
                'pat@example.com',
                {'ID': '123'},
                {'merge_fields': {}},
                {},
            )

        client = MagicMock()
        client.lists.set_list_member.side_effect = ApiClientError(
            json.dumps({'title': 'Other Failure', 'detail': 'Bad'})
        )
        with redirect_stdout(StringIO()):
            sync.update_changed(
                client,
                'list-id',
                'pat@example.com',
                {'ID': '123'},
                {'merge_fields': {}},
                {},
            )

        client = MagicMock()
        first_error = ApiClientError(json.dumps({
            'title': 'Invalid Resource',
            'detail': 'Bad address',
        }))
        retry_error = ApiClientError(json.dumps({
            'title': 'Retry Failed',
            'detail': 'Still bad',
        }))
        client.lists.set_list_member.side_effect = [first_error, retry_error]
        with redirect_stdout(StringIO()):
            sync.update_changed(
                client,
                'list-id',
                'pat@example.com',
                {'ID': '123'},
                {'merge_fields': {'ADDRESS': '123 Main St'}},
                {},
            )

    def test_sync_crud_audit_getlistid_and_archive_remaining_branches(self):
        client = MagicMock()
        sync.crud(client, 'list-id', {'ID': '', 'email': 'pat@example.com', 'status': 'Active'})
        sync.crud(client, 'list-id', {'ID': '123', 'email': 'invalid', 'status': 'Active'})

        client.lists.get_list_member.side_effect = ApiClientError(
            json.dumps({'title': 'Missing'})
        )
        with patch.object(sync, 'get_audience_data', return_value={}), \
             patch.object(sync, 'add') as add:
            sync.crud(client, 'list-id', {
                'ID': '123',
                'email': 'pat@example.com',
                'status': 'Active',
            })
        add.assert_called_once()

        client = MagicMock()
        client.lists.get_list_member.return_value = {'status': 'pending'}
        with patch.object(sync, 'get_audience_data', return_value={}), \
             patch.object(sync, 'update_if_changed') as update_if_changed:
            sync.crud(client, 'list-id', {
                'ID': '123',
                'email': 'pat@example.com',
                'status': 'Active',
            })
        update_if_changed.assert_called_once()

        sync.audit(client, 'list-id', {'ID': '', 'email': 'pat@example.com', 'status': 'Active'})
        sync.audit(client, 'list-id', {'ID': '123', 'email': 'invalid', 'status': 'Active'})

        client = MagicMock()
        client.lists.get_list_member.side_effect = ApiClientError(
            json.dumps({'title': 'Missing'})
        )
        with patch.object(sync, 'get_audience_data', return_value={}):
            sync.audit(client, 'list-id', {
                'ID': '123',
                'email': 'pat@example.com',
                'status': 'Active',
            })

        client = MagicMock()
        client.lists.get_list_member.return_value = {'status': 'subscribed'}
        with patch.object(sync, 'get_audience_data', return_value={}):
            sync.audit(client, 'list-id', {
                'ID': '123',
                'email': 'pat@example.com',
                'status': 'Deceased',
            })

        no_change_client = MagicMock()
        no_change_client.lists.get_list_member.return_value = {
            'status': 'subscribed',
            'merge_fields': {'FNAME': 'Pat'},
            'interests': {},
        }
        with patch.object(sync, 'get_audience_data', return_value={}), \
             patch.object(sync, 'build_data', return_value={
                 'merge_fields': {'FNAME': 'Pat'},
                 'interests': {},
             }), redirect_stdout(StringIO()):
            sync.audit(no_change_client, 'list-id', {
                'ID': '123',
                'email': 'pat@example.com',
                'status': 'Active',
            })

        old = {
            'merge_fields': {'FNAME': 'Pat'},
            'interests': {},
        }
        with patch.object(sync, 'build_data', return_value={
            'merge_fields': {'FNAME': 'Pat'},
            'interests': {},
        }), patch.object(sync, 'update_changed') as update_changed, \
             redirect_stdout(StringIO()):
            sync.update_if_changed(
                MagicMock(),
                'list-id',
                'pat@example.com',
                {'ID': '123'},
                old,
                {},
            )
        update_changed.assert_not_called()

        client.lists.get_all_lists.return_value = {
            'lists': [{'name': 'Members', 'id': 'list-id'}]
        }
        self.assertEqual(sync.getlistid(client, 'Members'), 'list-id')
        self.assertIsNone(sync.getlistid(client, 'Missing'))

        client = MagicMock()
        client.lists.delete_list_member.side_effect = ApiClientError(
            json.dumps({'title': 'Archive Failed'})
        )
        with redirect_stdout(StringIO()):
            sync.archive(client, 'list-id', {'ID': '123', 'email': 'invalid'})
