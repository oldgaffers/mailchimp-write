import json
from mailchimp_write.mailchimp import update_mailchimp

def update(action, before, after):
    if action == 'INSERT':
      update_mailchimp('added', after)
    elif action == 'MODIFY':
      update_mailchimp('changed', after)
    elif action == 'REMOVE':
      update_mailchimp('deleted', before)
    else:
       print('Unknown action', action)

def lambda_handler(event, context):
  # print(json.dumps(event))
  for record in event.get('Records', []):
    message = json.loads(record['body'])
    update(message['eventName'], message.get('oldImage', None), message.get('newImage', None))

