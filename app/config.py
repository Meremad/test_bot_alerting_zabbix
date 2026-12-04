import os, json

def env(k, default=''): return os.getenv(k, default)
MOCK=env('MOCK_MODE','true').lower()=='true'
CHANNEL=env('MM_CHANNEL_ID')
SECRET=env('CALLBACK_SECRET')
BASE=env('CALLBACK_PUBLIC_URL').rstrip('/')
POLL=max(5,int(env('POLL_INTERVAL','30')))
INTERVAL=max(30,int(env('REPORT_INTERVAL','3600')))
RETENTION=max(1,int(env('EVENT_RETENTION_DAYS','7')))
ENGINEERS=set(filter(None,env('ENGINEER_IDS').split(',')))
SOURCES=json.loads(env('ZABBIX_SOURCES','[]'))
AUTO=env('AUTO_REPORT','true').lower()=='true'
