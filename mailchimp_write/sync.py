import json
import hashlib
import mailchimp_marketing as MailchimpMarketing
from mailchimp_marketing.api_client import ApiClientError
from mailchimp_write.audience_data import get_audience_data
from mailchimp_write.payment import add_payment_methods
from mailchimp_write.addresses import empty_address

pp = 'b4eef6d017'
gc = 'a4ea66476c'
ignore_list = ['JOINED', 'ADDRESS']

def get_client():
    return MailchimpMarketing.Client()

def AreaMap(a):
  return {
  'BC': 'Bristol Channel',
  'DB': 'Dublin Bay',
  'EC': 'East Coast',
  'NE': 'North East',
  'NWa': 'North Wales',
  'NW': 'North West',
  'NI': 'Northern Ireland',
  'SC': 'Scotland',
  'SO': 'Solent',
  'SW': 'South West',
  'OS': 'Rest of World',
  'AM': 'The Americas',
  'EU': 'Continental Europe'
  }[a]

def add_joined(merge_fields, member):
  if member['Year Joined'] == '':
    merge_fields['JOINED'] = ''
  elif member['Year Joined'] == None:
    merge_fields['JOINED'] = ''
  else:
    merge_fields['JOINED'] = f"{member['Year Joined']}-01-01"

def add_area(interests, member, audience_data):
  if 'Area' not in audience_data:
    print('BAD audience data')
    return
  areas = audience_data['Area']
  mia = member['Interest Areas']
  if isinstance(mia, list):
    ia = set([AreaMap(a) for a in mia])
  elif mia.strip() == '':
    ia = set()
  else:
    ia = set([AreaMap(a) for a in member['Interest Areas'].split(',')])
  ia.add(member['Area'])
  for area in areas:
    interests[areas[area]] = area in ia

def add_membership_types(interests, member, audience_data):
  membership_types = audience_data['Membership Type']
  for k,v in membership_types.items():
    interests[v] = False
  if member['Membership Type'] == None:
    interests[membership_types['Single']] = True
  elif member['Membership Type'] == '':
    interests[membership_types['Single']] = True
  else:
    interests[membership_types[member['Membership Type']]] = True

def add_statuses(interests, member, audience_data):
  if member['Status'] == 'Deceased':
    return
  statuses = audience_data['Status']
  for k,v in statuses.items():
    interests[v] = False
  if member['Membership Type'] == None:
    interests[statuses['Not Paid']] = True
  elif member['Membership Type'] == '':
    interests[statuses['Not Paid']] = True
  else:
    interests[statuses[member['Status']]] = True

def boolToMailchimpBool(val):
  if val:
    return '1'
  return '0'

def build_data(member, audience_data):
    younger_member = audience_data.get('Options', {}).get('Younger Member', False);
    small_boats = audience_data.get('Options', {}).get('Interested in events for small boats', False);
    primary = audience_data.get('Family Member', {}).get('Primary', True);
    use_email = audience_data.get('Contact Method', {}).get('Email', False);
    interests = {
       younger_member: member.get('Younger Member', False),
       small_boats: member['Trailer'], # Small Boat Events
       primary: member['Primary'] or member['Primary'] == None, # Family Member
       use_email: member['Email'] != '' # contact via email
    }
    add_payment_methods(interests, member, audience_data)
    add_area(interests, member, audience_data)
    add_membership_types(interests, member, audience_data)
    add_statuses(interests, member, audience_data)
    merge_fields = {
        'SALUTATION': member['Salutation'], 
        'FNAME': member['Firstname'].strip(),
        'LNAME': member['Lastname'].strip(),
        'PHONE': '', # member['Telephone'],
        'MOBILE': '', # member['Mobile'],
        'ADDRESS': empty_address(),
        'MEMBER': int(member['Member Number']),
        'REASON': member['Reason For Joining'],
        'GOLD': int(member['ID']),
        'GDPR': boolToMailchimpBool(member['GDPR'])
    }
    if merge_fields['REASON'] == None:
      merge_fields['REASON'] = ''
    # add_address(merge_fields)
    add_joined(merge_fields, member)
    return {
      "status": "subscribed",
      "merge_fields": merge_fields,
      "interests": interests,
    }

def search(client, list, query):
  result = []
  try:
    response = client.searchMembers.search(query, list_id=list)
    r = response['full_search']
    return r['members']
  except ApiClientError as error:
    try:
      e = json.loads(error.text)
      # print(f'{e["title"]} searching for {query}')
    except:
      print(error)
  return result

def mc_key(email):
  return hashlib.md5(email.lower().strip().encode('utf-8')).hexdigest()

def entries_for_member(client, list, member):
  r = []
  matches = search(client, list, f'{member["Firstname"]} {member["Lastname"]}')
  id = int(member['ID'])
  for match in matches:
    match_id = match['merge_fields']['GOLD']
    if match_id == id:
      r.append(match)
  return r

def delete(client, list, email):
  try:
    r = client.lists.delete_list_member(list, mc_key(email))
    # print('archived', email)
  except ApiClientError as error:
    e = json.loads(error.text)
    print(f'{e["title"]} deleting {email}')

def delete_old_email(client, list, email, member):
  matches = entries_for_member(client, list, member)
  if len(matches)>1:
    for match in matches:
      match_email = match['email_address']
      if match_email != email:
        delete(client, list, match_email)

def add(client, list, email, member, audience_data):
  data = build_data(member, audience_data)
  data['email_address'] = email
  try:
    response = client.lists.add_list_member(list, data)
    # print('added', email)
  except ApiClientError as error:
    e = json.loads(error.text)
    print(error.text)
    if e['title'] == 'Invalid Resource':
      e = json.loads(error.text)
      # print(f'{e["title"]} adding {member["ID"]} {member["Lastname"]} {email}, {e["detail"]}')
      if 'errors' in e:
        print(e['errors'])
      try:
        address = data['merge_fields']['ADDRESS']
        del data['merge_fields']['ADDRESS']
        response = client.lists.add_list_member(list, data)
        # print(f'added {member["Email"]} omitting invalid address {address}')
      except ApiClientError as error:
        e = json.loads(error.text)
        # print(f'{e["title"]} adding {member["ID"]} {member["Lastname"]} {email}')
        return
    elif e['title'] == 'Resource Not Found':
      print(f'{e["title"]} for {member["ID"]}')
    elif e['title'] == 'Member In Compliance State':
      print(f'{e["title"]} for {member["ID"]}')
      print(e['detail'])
    else:
      e = json.loads(error.text)
      print(f'{e["title"]} adding {member["ID"]}')

def same(old, new, deflt=''):
  r = {}
  for key in new:
    o = old.get(key, deflt)
    if o != new[key]:
        r.update({ key: new[key] })
  for key in old:
    n = new.get(key, deflt)
    if old[key] != n:
        r.update({ key: n })
  return r

def same_permissions(old, new):
  for p in old:
    for q in new:
      if p['marketing_permission_id'] == q['marketing_permission_id']:
        if p['enabled'] != q['enabled']:
          return False, { 'old': old, 'new': new }
  return True, None

def has_changed(old, new):
  # print('old', old)
  # print('new', new)
  for key in ignore_list:
    if key in old['merge_fields']:
      del old['merge_fields'][key]
    if key in new['merge_fields']:
      del new['merge_fields'][key]
  dm = same(old['merge_fields'], new['merge_fields'])
  #if s == False:
  #  return True, d
  di = same(old['interests'], new['interests'], False)
  d = { **dm, **di }
  if len(d) > 0:
    return True, d
  #if same_permissions(old['marketing_permissions'], new['marketing_permissions']) == False:
  #  print(old['marketing_permissions'])
  #  print(new['marketing_permissions'])
  #  return True
  return False, None

def update_changed(client, list, email, member, data, changes):
  # print('changes', changes)
  hash = mc_key(email)
  data['status_if_new'] = 'subscribed'
  try:
    client.lists.set_list_member(list, hash, data)
    print(f'updated member with GOLD ID {member["ID"]} with changes {changes}')
  except ApiClientError as error:
    try:
      e = json.loads(error.text)
      print('json', e)
      print(error)
    except:
      print('can\'t parse error', error)
      e = {'title': 'no idea'}
    print(json.dumps(e))
    if e['title'] == 'Invalid Resource':
      try:
        if 'ADDRESS' in data['merge_fields']:
          address = data['merge_fields']['ADDRESS']
          del data['merge_fields']['ADDRESS']
          client.lists.set_list_member(list, hash, data)
          print(f'updated member with GOLD ID {member["ID"]} omitting invalid address {address}')
      except ApiClientError as error:
        e = json.loads(error.text)
        print(f'{e["title"]} for member with GOLD ID {member["ID"]}')
        if 'detail' in e:
          print(e['detail'])
    elif e['title'] == 'Resource Not Found':
      print(f'{e["title"]} for member with GOLD ID {member["ID"]}')
    elif e['title'] == 'Member In Compliance State':
      print(f'{e["title"]} for member with GOLD ID {member["ID"]}')
      print(e['detail'])
    else:
      print(f'{e["title"]} for member with GOLD ID {member["ID"]}')
      if 'detail' in e:
        print(e['detail'])

def update_if_changed(client, list, email, member, old, audience_data):
  data = build_data(member, audience_data)
  changed, changes = has_changed(old, data)
  if changed:
    update_changed(client, list, email, member, data, changes)
  else:
    print(f'no change to member with GOLD ID {member["ID"]}')

def crud(client, list, member):
  if member['ID'] == '':
    print('bad member data', json.dumps(member))
    return
  email = member['Email'].lower().strip()
  if '@' not in email:
    return
  try:
    response = client.lists.get_list_member(list, mc_key(email))
  except ApiClientError as error:
    response = { 'status': 'missing' }
    print(f'error getting data for member with GOLD ID {member["ID"]}: {json.loads(error.text)}')
  audience_data = get_audience_data(client, list, member)
  if response['status'] in ['missing', 'archived']:
    if member['Status'] in ['Left OGA', 'Deceased']:
      archive(client, list, member)
      # print('no change to ex member', email)
    else:
      add(client, list, email, member, audience_data)
  else:
    if response['status'] != 'subscribed':
      print(f'unknown response {response['status']} fetching existing data for member with GOLD ID {member["ID"]}')
    if member['Status'] in ['Left OGA', 'Deceased']:
      archive(client, list, member)
    else:
      update_if_changed(client, list, email, member, response, audience_data)
  delete_old_email(client, list, email, member)

def audit(client, list, member, fix=False):
  if member['ID'] == '':
    print('audit bad member data', json.dumps(member))
    return
  email = member['Email'].lower().strip()
  if '@' not in email:
    return
  try:
    response = client.lists.get_list_member(list, mc_key(email))
  except ApiClientError as error:
    print(f'error getting data for member with GOLD ID {member["ID"]}: {json.loads(error.text)}')
    response = { 'status': 'missing' }
  audience_data = get_audience_data(client, list, member)
  if response['status'] in ['missing', 'archived']:
    print(f"audit {email} id {member['ID']} mailchimp status {response['status']}")
    return
  else:
    if member['Status'] in ['Left OGA', 'Deceased']:
      print(f"audit should archive {email} {member['Status']}")
      return
  data = build_data(member, audience_data)
  changed, changes = has_changed(response, data)
  if changed:
    print(f"audit out of sync {email} {json.dumps(changes)}", json.dumps(member))
    if fix:
      update_changed(client, list, email, member, data, changes)
  else:
    print('audit no change to', email)

def getlistid(client, name):
  r = client.lists.get_all_lists()
  for l in r['lists']:
    if l['name'] == name:
      return l['id']

def archive(client, list, member):
  if '@' not in member['Email']:
    print(f'Archive requested but email address not valid for member with GOLD ID {member["ID"]}')
  email = member['Email'].lower().strip()
  hash = hashlib.md5(email.lower().encode('utf-8')).hexdigest()
  try:
    r = client.lists.delete_list_member(list, hash)
    print(f'archived member with GOLD ID {member["ID"]}')
  except ApiClientError as error:
    print(f'Error archiving member with GOLD ID {member["ID"]} : {error.text}')
