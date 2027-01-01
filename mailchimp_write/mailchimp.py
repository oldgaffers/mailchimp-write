import json
import os
from mailchimp_write.sync import get_client, getlistid, crud, archive, audit

def update_mailchimp(action, member):
  # print('update_mailchimp', action, member)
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
