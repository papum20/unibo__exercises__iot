import time
import json

import paho.mqtt.client as mqtt
import pandas as pd
from prophet import Prophet
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.metrics import r2_score
import matplotlib.pyplot as plt

from pathlib import Path

import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.preprocessing import StandardScaler



# Connect to the MQTT broker with credentials displayed below

MQTT_BROKER_URI	= "INSERT URI"
MQTT_PORT		= 8080
MQTT_USERNAME	= "INSERT USERNAME"
MQTT_PASSWORD	= "INSERT PASSWORD"

# MQTT topics
TOPIC		= "sensor/pressure"
TOPIC_out	= "sensor/forecast"


ID_MY = "DD"


FORECAST_QUEUE_LEN = 9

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



LOOKBACK = 10

def run_one_int8_inference(tflite_path: Path, input_sample: np.ndarray) -> float:
    """
    Run one prediction using an int8 TFLite model.

    Parameters
    ----------
    tflite_path:
        Path to the int8 .tflite model.

    input_sample:
        One normalized input sample with shape (10,).

    Returns
    -------
    Predicted normalized temperature.
    """

    interpreter = tf.lite.Interpreter(model_path=str(tflite_path))
    interpreter.allocate_tensors()

    input_details = interpreter.get_input_details()[0]
    output_details = interpreter.get_output_details()[0]

    input_index = input_details["index"]
    output_index = output_details["index"]

    input_scale, input_zero_point = input_details["quantization"]
    output_scale, output_zero_point = output_details["quantization"]

    input_float = input_sample.reshape(1, LOOKBACK).astype(np.float32)

    if input_details["dtype"] == np.int8:
        input_int8 = input_float / input_scale + input_zero_point
        input_int8 = np.clip(np.round(input_int8), -128, 127).astype(np.int8)
        interpreter.set_tensor(input_index, input_int8)
    else:
        interpreter.set_tensor(input_index, input_float.astype(input_details["dtype"]))

    interpreter.invoke()

    output = interpreter.get_tensor(output_index)

    if output_details["dtype"] == np.int8:
        output_float = (output.astype(np.float32) - output_zero_point) * output_scale
    else:
        output_float = output.astype(np.float32)

    return float(output_float.reshape(-1)[0])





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

# model
scaler = StandardScaler()


try:
	print("Connecting to MQTT broker...")
	mqtt_client.connect(MQTT_BROKER_URI, MQTT_PORT, keepalive=60)
	
	mqtt_client.loop_start()


	forecast_lastTime	= time.time()
	
	while True:

		if len(pressure_df) > FORECAST_QUEUE_LEN:

			# prediction

			y_test = pressure_df['value'][-FORECAST_QUEUE_LEN:].values.reshape(-1, 1)		
			print(f"Test values:\n{y_test.flatten()}")

			# Test model 
			prediction_norm = run_one_int8_inference(Path("model_int8.tflite"), y_test.flatten())

			prediction_celsius = scaler.inverse_transform([[prediction_norm]])[0, 0]
			true_celsius = scaler.inverse_transform(y_test[0].reshape(1, 1))[0, 0]


			# Publish to the output topic
							
			payload = {
				"value"	: float(true_celsius),
				"id"	: ID_MY
			}

			mqtt_client.publish(TOPIC_out, json.dumps(payload))
			print(f"Published forecast: {payload}")

		time.sleep(1)
		
except KeyboardInterrupt:
	print("Stopping...")
	mqtt_client.loop_stop()
	mqtt_client.disconnect()