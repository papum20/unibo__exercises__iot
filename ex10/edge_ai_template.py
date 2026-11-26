"""
Complete exercise example: Feed-forward neural network + 8-bit quantization for TinyML / ESP32.

This script shows a complete pipeline:

1. Load a temperature time series from CSV
2. Convert it into supervised learning windows with 10 previous values
3. Build a simple feed-forward deep learning model
4. Train the model
5. Quantize the model to int8 using TensorFlow Lite
6. Run one inference with the quantized model
7. Export the quantized .tflite model as a C array for ESP32

Input example
-------------
Given a temperature sequence:

    T0, T1, T2, ..., TN

The model input is:

    [T0, T1, ..., T9]

and the target is:

    T10

So the network has exactly 10 input values and predicts the next temperature.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.preprocessing import StandardScaler


LOOKBACK = 10
TEMPERATURE_COL = "Temperature"


def create_windows(series: np.ndarray, lookback: int = LOOKBACK):
    """
    Convert a 1D temperature series into input/output pairs.

    Parameters
    ----------
    series:
        1D numpy array containing normalized temperature values.

    lookback:
        Number of previous values used to predict the next one.

    Returns
    -------
    X:
        Shape: (samples, 10)

    y:
        Shape: (samples, 1)
    """

    X = []
    y = []

    for i in range(len(series) - lookback):
        X.append(series[i : i + lookback])
        y.append(series[i + lookback])

    X = np.asarray(X, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32).reshape(-1, 1)

    return X, y


def build_feed_forward_model(input_size: int = LOOKBACK) -> tf.keras.Model:
    """
    Build a simple feed-forward neural network.

    Architecture:
        Input: 10 values
        Dense(32) + ReLU
        Dense(16) + ReLU
        Output: 1 value
    """

    model = tf.keras.Sequential(
        [
            tf.keras.layers.Input(shape=(input_size,)),
            tf.keras.layers.Dense(32, activation="relu"),
            tf.keras.layers.Dense(16, activation="relu"),
            tf.keras.layers.Dense(1),
        ]
    )

    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=1e-3),
        loss="mse",
        metrics=[tf.keras.metrics.MeanAbsoluteError(name="mae")],
    )

    return model


def train_model(
    model: tf.keras.Model,
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: np.ndarray,
    y_val: np.ndarray,
    epochs: int = 30,
    batch_size: int = 32,
):
    """
    Train the neural network.
    """

    callbacks = [
        tf.keras.callbacks.EarlyStopping(
            monitor="val_loss",
            patience=6,
            restore_best_weights=True,
        )
    ]

    history = model.fit(
        X_train,
        y_train,
        validation_data=(X_val, y_val),
        epochs=epochs,
        batch_size=batch_size,
        callbacks=callbacks,
        verbose=2,
    )

    return history


def quantize_model_int8(
    model: tf.keras.Model,
    representative_data: np.ndarray,
    output_path: Path,
):
    """
    Convert a trained Keras model into a fully int8 quantized TFLite model.
    """

    def representative_dataset():
        n = min(100, len(representative_data))

        for i in range(n):
            sample = representative_data[i : i + 1].astype(np.float32)
            yield [sample]

    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = representative_dataset
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    converter.inference_input_type = tf.int8
    converter.inference_output_type = tf.int8

    tflite_model = converter.convert()
    output_path.write_bytes(tflite_model)


def convert_float32_tflite(model: tf.keras.Model, output_path: Path):
    """
    Convert the trained Keras model to a non-quantized float32 TFLite model.
    This is useful for comparing model size.
    """

    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    tflite_model = converter.convert()
    output_path.write_bytes(tflite_model)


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


def predict_int8_model(tflite_path: Path, X: np.ndarray) -> np.ndarray:
    """
    Run inference on multiple samples using the int8 TFLite model.
    """

    predictions = []

    for sample in X:
        pred = run_one_int8_inference(tflite_path, sample)
        predictions.append(pred)

    return np.asarray(predictions, dtype=np.float32).reshape(-1, 1)


def write_c_array(
    tflite_path: Path,
    output_cc_path: Path,
    var_name: str = "temperature_model",
):
    """
    Convert a .tflite model into a C/C++ array for ESP32.
    """

    data = tflite_path.read_bytes()

    with output_cc_path.open("w") as f:
        f.write("#include <cstdint>\n\n")
        f.write(f"alignas(16) const unsigned char {var_name}[] = {{\n")

        for i in range(0, len(data), 12):
            chunk = data[i : i + 12]
            f.write("  " + ", ".join(f"0x{b:02x}" for b in chunk) + ",\n")

        f.write("};\n")
        f.write(f"const unsigned int {var_name}_len = {len(data)};\n")


def load_temperature_series(csv_path: str, temperature_col: str = TEMPERATURE_COL) -> np.ndarray:
    """
    Load the temperature column from a CSV file.
    """

    df = pd.read_csv(csv_path)

    if temperature_col not in df.columns:
        raise ValueError(
            f"Column '{temperature_col}' not found in CSV. "
            f"Available columns are: {list(df.columns)}"
        )

    temperature = df[temperature_col].dropna().to_numpy(np.float32)

    return temperature


def split_dataset(X: np.ndarray, y: np.ndarray):
    """
    Split the dataset into train, validation and test sets.
    """

    n = len(X)
    train_end = int(n * 0.70)
    val_end = int(n * 0.85)

    X_train, y_train = X[:train_end], y[:train_end]
    X_val, y_val = X[train_end:val_end], y[train_end:val_end]
    X_test, y_test = X[val_end:], y[val_end:]

    return X_train, y_train, X_val, y_val, X_test, y_test


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default="tetuan.csv", help="Path to the CSV file")
    parser.add_argument("--temperature-col", default=TEMPERATURE_COL)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--out", default="exercise_artifacts")
    args = parser.parse_args()

    np.random.seed(42)
    tf.random.set_seed(42)

    artifact_dir = Path(args.out)
    artifact_dir.mkdir(exist_ok=True)

    # --------------------------------------------------------
    # 1. Load data
    # --------------------------------------------------------

    temperature = load_temperature_series(
        csv_path=args.csv,
        temperature_col=args.temperature_col,
    )

    # --------------------------------------------------------
    # 2. Normalize data
    # --------------------------------------------------------

    scaler = StandardScaler()
    temperature_norm = scaler.fit_transform(temperature.reshape(-1, 1)).reshape(-1)

    # --------------------------------------------------------
    # 3. Create 10-column supervised dataset
    # --------------------------------------------------------

    X, y = create_windows(temperature_norm, LOOKBACK)

    # --------------------------------------------------------
    # 4. Train / validation / test split
    # --------------------------------------------------------

    X_train, y_train, X_val, y_val, X_test, y_test = split_dataset(X, y)

    # --------------------------------------------------------
    # 5. Build and train model
    # --------------------------------------------------------

    model = build_feed_forward_model(input_size=LOOKBACK)
    model.summary()

    train_model(
        model,
        X_train,
        y_train,
        X_val,
        y_val,
        epochs=args.epochs,
        batch_size=args.batch_size,
    )

    # --------------------------------------------------------
    # 6. Save original model and TFLite models
    # --------------------------------------------------------

    keras_path = artifact_dir / "temperature_ff.keras"
    float_tflite_path = artifact_dir / "temperature_ff_float32.tflite"
    int8_tflite_path = artifact_dir / "temperature_ff_int8.tflite"

    model.save(keras_path)
    convert_float32_tflite(model, float_tflite_path)
    quantize_model_int8(model, X_train, int8_tflite_path)

    # --------------------------------------------------------
    # 7. Evaluate original Keras model
    # --------------------------------------------------------

    y_test_celsius = scaler.inverse_transform(y_test)

    pred_keras_norm = model.predict(X_test, verbose=0)
    pred_keras_celsius = scaler.inverse_transform(pred_keras_norm)

    mae_keras = mean_absolute_error(y_test_celsius, pred_keras_celsius)
    mse_keras = mean_squared_error(y_test_celsius, pred_keras_celsius)

    # --------------------------------------------------------
    # 8. Evaluate int8 TFLite model
    # --------------------------------------------------------

    pred_int8_norm = predict_int8_model(int8_tflite_path, X_test)
    pred_int8_celsius = scaler.inverse_transform(pred_int8_norm)

    mae_int8 = mean_absolute_error(y_test_celsius, pred_int8_celsius)
    mse_int8 = mean_squared_error(y_test_celsius, pred_int8_celsius)

    # --------------------------------------------------------
    # 9. Run one quantized inference
    # --------------------------------------------------------

    sample = X_test[0]
    prediction_norm = run_one_int8_inference(int8_tflite_path, sample)

    prediction_celsius = scaler.inverse_transform([[prediction_norm]])[0, 0]
    true_celsius = scaler.inverse_transform(y_test[0].reshape(1, 1))[0, 0]

    # --------------------------------------------------------
    # 10. Export C array for ESP32
    # --------------------------------------------------------

    cc_path = artifact_dir / "temperature_ff_int8.cc"
    write_c_array(int8_tflite_path, cc_path)

    # --------------------------------------------------------
    # 11. Save normalization constants
    # --------------------------------------------------------

    constants_path = artifact_dir / "normalization_constants.txt"
    constants_path.write_text(
        f"temperature_mean = {float(scaler.mean_[0])}\n"
        f"temperature_scale = {float(scaler.scale_[0])}\n"
        "\n"
        "Normalize input on ESP32 as:\n"
        "x_norm = (x_raw - temperature_mean) / temperature_scale\n"
        "\n"
        "Denormalize output on ESP32 as:\n"
        "temperature_celsius = y_norm * temperature_scale + temperature_mean\n"
    )

    # --------------------------------------------------------
    # 12. Print results
    # --------------------------------------------------------

    print("\n=== Model sizes ===")
    print(f"Keras model:       {os.path.getsize(keras_path)} bytes")
    print(f"TFLite float32:    {os.path.getsize(float_tflite_path)} bytes")
    print(f"TFLite int8:       {os.path.getsize(int8_tflite_path)} bytes")

    print("\n=== Test metrics ===")
    print(f"Keras MAE:         {mae_keras:.6f} °C")
    print(f"Keras MSE:         {mse_keras:.6f} °C²")
    print(f"Int8 TFLite MAE:   {mae_int8:.6f} °C")
    print(f"Int8 TFLite MSE:   {mse_int8:.6f} °C²")

    print("\n=== One int8 inference ===")
    print(f"Predicted temperature: {prediction_celsius:.3f} °C")
    print(f"True temperature:      {true_celsius:.3f} °C")

    print("\n=== Files generated ===")
    print(f"Keras model:             {keras_path}")
    print(f"TFLite float32 model:    {float_tflite_path}")
    print(f"TFLite int8 model:       {int8_tflite_path}")
    print(f"C array for ESP32:       {cc_path}")
    print(f"Normalization constants: {constants_path}")


if __name__ == "__main__":
    main()