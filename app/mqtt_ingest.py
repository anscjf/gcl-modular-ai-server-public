"""MQTT ingestion. Payload validation and idempotency are shared with the HTTP API."""
import json, logging, os
from .schemas import TelemetryInput
from .store import Store

def ingest(store, topic, payload):
    parts=topic.split('/')
    if len(parts)!=3 or parts[0]!='campus' or parts[2]!='telemetry':
        raise ValueError('Expected campus/{project_id}/telemetry')
    if len(payload)>16000:raise ValueError('Payload too large')
    project_id=parts[1]
    if not store.get_project(project_id):raise ValueError('Unknown project')
    data=json.loads(payload);data['source']='sensor'
    reading=TelemetryInput.model_validate(data)
    return store.add_reading(project_id,reading)

def main():
    import paho.mqtt.client as mqtt
    logging.basicConfig(level=logging.INFO)
    host=os.environ.get('MQTT_HOST')
    if not host:raise SystemExit('MQTT_HOST is required')
    store=Store()
    client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='campus-ingest')
    if os.getenv('MQTT_USER'):client.username_pw_set(os.environ['MQTT_USER'],os.getenv('MQTT_PASSWORD'))
    if os.getenv('MQTT_TLS')=='1':client.tls_set(ca_certs=os.getenv('MQTT_CA_FILE'))
    def on_connect(client,userdata,flags,reason_code,properties):
        if reason_code==0:client.subscribe('campus/+/telemetry',qos=1)
        else:logging.error('MQTT connect failed: %s',reason_code)
    def on_message(client,userdata,message):
        try:
            r=ingest(store,message.topic,message.payload)
            logging.info('Telemetry %s','stored' if r else 'duplicate ignored')
        except Exception:logging.exception('Telemetry rejected')
    client.on_connect=on_connect;client.on_message=on_message
    client.connect(host,int(os.getenv('MQTT_PORT','1883')),keepalive=60)
    client.loop_forever(retry_first_connection=True)

if __name__=='__main__':main()
