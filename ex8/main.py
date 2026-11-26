import time
import json

import paho.mqtt.client as mqtt
from influxdb_client_3 import InfluxDBClient3, Point

# Connect to the MQTT broker with credentials displayed below

MQTT_BROKER_URI	= "INSERT URI"
MQTT_PORT		= 8080
MQTT_USERNAME	= "INSERT USERNAME"
MQTT_PASSWORD	= "INSERT PASSWORD"

# MQTT topics
TOPICS = {
	"TOPIC_ESP32_TEMP"	: "sensor/esp32_temp",
	"TOPIC_ROOM_TEMP"	: "sensor/room_temp",
	"TOPIC_ROOM_HUM"	: "sensor/room_hum"
}


INFLUX_DB_URL		= "https://us-east-1-1.aws.cloud2.influxdata.com"
INFLUX_ACCESS_TOKEN = "pxyjvj8deP3r1LpRlpSPEa_lccqS7pWUFfahBp-1MC3zIUhqp-i1vQJkx4jwoCz0mPny-JuLctCTA79ufm6s1Q=="
INFLUX_ORG			= "unibo_iot"
INFLUX_BUCKET		= "classtest"

INFLUX_MEASUREMENT_ESP32_TEMP	= "in_temp"
INFLUX_MEASUREMENT_ROOM_TEMP	= "out_temp"
INFLUX_MEASUREMENT_ROOM_HUM		= "out_hum"
MEASUREMENTS = [
	INFLUX_MEASUREMENT_ESP32_TEMP,
	INFLUX_MEASUREMENT_ROOM_TEMP,
	INFLUX_MEASUREMENT_ROOM_HUM
]
ID_MY = "DD"


MEAN_INTERVAL_S		= 60
QUERY_INTERVAL_S	= 5

esp32_temps = []
room_temps	= []
room_hums	= []
mean_esp32_temp	= None
mean_room_temp	= None
mean_room_hum	= None



# Callback functions
def on_connect(client, userdata, flags, rc, properties=None):
	if rc == 0:
		print("Connected to MQTT broker successfully")
		# Subscribe to all topics
		for topic in TOPICS.values():
			client.subscribe(topic)
			print(f"Subscribed to {topic}")
	else:
		print(f"Connection failed with code {rc}")


def on_message(client, userdata, msg):
	print(f"Received message from {msg.topic}: {msg.payload.decode()}")

	msg_json = msg.payload.decode()
	try:
		data = json.loads(msg_json)
		print(f"Parsed JSON data: {data}")
	except json.JSONDecodeError:
		print("Failed to decode JSON")

	if msg.topic == TOPICS["TOPIC_ESP32_TEMP"]:
		esp32_temps.append(data['value'])
	elif msg.topic == TOPICS["TOPIC_ROOM_TEMP"]:
		room_temps.append(data['value'])
	elif msg.topic == TOPICS["TOPIC_ROOM_HUM"]:
		room_hums.append(data['value'])
	else:
		print(f"Unknown topic in message: {msg.topic}")


def on_disconnect(client, userdata, rc):
	if rc != 0:
		print(f"Unexpected disconnection with code {rc}")
	else:
		print("Disconnected from MQTT broker")

# Create MQTT client
mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

# Set callbacks
mqtt_client.on_connect		= on_connect
mqtt_client.on_message		= on_message
mqtt_client.on_disconnect	= on_disconnect

# Set authentication
mqtt_client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)

try:
	print("Connecting to MQTT broker...")
	mqtt_client.connect(MQTT_BROKER_URI, MQTT_PORT, keepalive=60)
	
	mqtt_client.loop_start()

	influx_client = InfluxDBClient3(token=INFLUX_ACCESS_TOKEN,
                        host=INFLUX_DB_URL,
                        org=INFLUX_ORG,
						database=INFLUX_BUCKET,
						#bucket=INFLUX_BUCKET
						)
	

	calcMean_lastTime	= time.time()
	dbQuery_lastTime	= time.time()
	
	while True:
		current_time = time.time()

		if current_time - calcMean_lastTime >= MEAN_INTERVAL_S:
			
			if esp32_temps:
				mean_esp32_temp = sum(esp32_temps) / len(esp32_temps)
				print(f"Mean ESP32 Temperature: {mean_esp32_temp:.2f} °C")
				esp32_temps.clear()

				point = Point(INFLUX_MEASUREMENT_ESP32_TEMP).tag("id", ID_MY).field("temperature", mean_esp32_temp)
				influx_client.write(point)
				print(f"Wrote ESP32 temperature to InfluxDB: {mean_esp32_temp:.2f} °C")
			else:
				print("No ESP32 temperature data received in this interval")

			if room_temps:
				mean_room_temp = sum(room_temps) / len(room_temps)
				print(f"Mean Room Temperature: {mean_room_temp:.2f} °C")
				room_temps.clear()

				point = Point(INFLUX_MEASUREMENT_ROOM_TEMP).tag("id", ID_MY).field("temperature", mean_room_temp)
				influx_client.write(point)
				print(f"Wrote room temperature to InfluxDB: {mean_room_temp:.2f} °C")
			else:
				print("No room temperature data received in this interval")

			if room_hums:
				mean_room_hum = sum(room_hums) / len(room_hums)
				print(f"Mean Room Humidity: {mean_room_hum:.2f} %")
				room_hums.clear()

				point = Point(INFLUX_MEASUREMENT_ROOM_HUM).tag("id", ID_MY).field("humidity", mean_room_hum)
				influx_client.write(point)
				print(f"Wrote room humidity to InfluxDB: {mean_room_hum:.2f} %")
			else:
				print("No room humidity data received in this interval")

			calcMean_lastTime = current_time


		if current_time - dbQuery_lastTime >= QUERY_INTERVAL_S:

			for measurement in MEASUREMENTS:
				query	= f"select * from {measurement}"
				print(f"\nQuerying InfluxDB with: {query}")
				reader	= influx_client.query(query=query, language="sql")
				table	= reader.read_all()
				print(table.to_pandas().to_markdown())

		time.sleep(1)
		
except KeyboardInterrupt:
	print("Stopping...")
	mqtt_client.loop_stop()
	mqtt_client.disconnect()