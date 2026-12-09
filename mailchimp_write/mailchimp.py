import json
import os
from mailchimp_write.sync import get_client, getlistid, crud, archive, audit

def mapMemberField(k):
    keymap = {
        'interests': 'Interest Areas', 
        'membership': 'Member Number',
        'payment': 'Payment Method', 
        'ID': 'ID',
        'GDPR': 'GDPR',
    }
    if k in keymap:
        k = keymap[k]
    else:
        k = k.replace('_', ' ').title()
    return k

def mapMemberFields(record):
    return {mapMemberField(k): v for k, v in record.items()}

def update_mailchimp(action, record):
  # print('update_mailchimp', action, record)
  member = mapMemberFields(record)
  apiKey = os.environ['API_KEY']
  server = os.environ['SERVER']
  audience = os.environ['AUDIENCE']
  client = get_client()
  client.set_config({
   "api_key": apiKey,
   "server": server,
  })
  list = getlistid(client, audience)
  if action == 'added':
    # print('add', member)
    crud(client, list, member)
  elif action == 'changed':
    # print('change', member)
    crud(client, list, member)
  elif action == 'deleted':
    # print('delete', member)
    archive(client, list, member)
  elif action == 'audit':
    # print('audit', member)
    audit(client, list, member)
  else:
    print(action, json.dumps(member))
