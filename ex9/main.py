import time
import json

import paho.mqtt.client as mqtt
import pandas as pd
from prophet import Prophet
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.metrics import r2_score
import matplotlib.pyplot as plt

# Connect to the MQTT broker with credentials displayed below

MQTT_BROKER_URI	= "INSERT URI"
MQTT_PORT		= 8080
MQTT_USERNAME	= "INSERT USERNAME"
MQTT_PASSWORD	= "INSERT PASSWORD"

# MQTT topics
TOPIC		= "sensor/pressure"
TOPIC_out	= "sensor/forecast"


ID_MY = "DD"


FORECAST_INTERVAL_S	= 10

pressure_df = pd.DataFrame(columns=['timestamp', 'value'])




def train_model() -> pd.DataFrame:

	model = Prophet(
		daily_seasonality	= True,   
		weekly_seasonality	= False,
		yearly_seasonality	= False
	)
	
	split_idx = int(len(pressure_df) * 0.9)
	train_df	= pressure_df.iloc[:split_idx].copy()
	test_df		= pressure_df.iloc[split_idx:].copy()

	train_prophet = train_df.reset_index()[["timestamp", "value"]]
	train_prophet.columns = ["ds", "y"]
	# Convert Unix timestamp float to datetime
	train_prophet['ds'] = pd.to_datetime(train_prophet['ds'], unit='s')

	test_prophet = test_df.reset_index()[["timestamp", "value"]]
	test_prophet.columns = ["ds", "y"]
	# Convert Unix timestamp float to datetime
	test_prophet['ds'] = pd.to_datetime(test_prophet['ds'], unit='s')
 
	model.fit(train_prophet)


	future = model.make_future_dataframe(
		periods=len(test_prophet),
		freq="h"
	)

	forecast = model.predict(future)
	forecast_test = forecast.tail(len(test_prophet))

	y_pred = forecast_test["yhat"].values
	y_true = test_prophet["y"].values
	mae = mean_absolute_error(y_true, y_pred)
	mse = mean_squared_error(y_true, y_pred)
	r2 = r2_score(y_true, y_pred)


	print("Rsquare:", r2)
	print("MAE:", mae)
	print("MSE:", mse)

	plt.figure(figsize=(12, 5))

	plt.plot(train_prophet["ds"], train_prophet["y"], label="Train")
	plt.plot(test_prophet["ds"], test_prophet["y"], label="Test")
	plt.plot(forecast_test["ds"], forecast_test["yhat"], label="Forecast")

	plt.legend()
	plt.title("Prophet Forecast")
	plt.xlabel("DateTime")
	plt.ylabel("Temperature")
	plt.grid(True)
	plt.show()

	return forecast_test[["ds", "yhat"]]



# Callback functions
def on_connect(client, userdata, flags, rc, properties=None):
	if rc == 0:
		print("Connected to MQTT broker successfully")
		# Subscribe to all topics
		client.subscribe(TOPIC)
		print(f"Subscribed to {TOPIC}")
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

	if msg.topic == TOPIC:
		pressure_df.loc[len(pressure_df)] = [time.time(), data['value']]
		print(f"Updated pressure DataFrame:\n{pressure_df}")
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


	forecast_lastTime	= time.time()
	
	while True:
		current_time = time.time()

		if current_time - forecast_lastTime >= FORECAST_INTERVAL_S:
			
			print(f"Forecasting with length {len(pressure_df)}...")

			if len(pressure_df) > 3:
				forecast = train_model()

				# Get the latest forecast value
				latest_forecast = forecast.iloc[-1]
				
				payload = {
					"timestamp"	: str(latest_forecast['ds']),
					"value"		: float(latest_forecast['yhat']),
					"id"		: ID_MY
				}

				# Publish to the output topic
				mqtt_client.publish(TOPIC_out, json.dumps(payload))
				print(f"Published forecast: {payload}")

			forecast_lastTime = current_time

		time.sleep(1)
		
except KeyboardInterrupt:
	print("Stopping...")
	mqtt_client.loop_stop()
	mqtt_client.disconnect()