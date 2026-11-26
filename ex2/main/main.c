#include <stdio.h>
#include "driver/temperature_sensor.h"
#include "esp_log.h"
#include "esp_random.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define TEMPERATURE_NOISE_MIN -0.5
#define TEMPERATURE_NOISE_MAX 0.5


double get_random(double min, double max) {
	return (esp_random() / (float)UINT32_MAX) * (max - min) + min;	//Random [min:max]
}

temperature_sensor_handle_t temp_sensor = NULL;

void init_temperature_sensor() {
    temperature_sensor_config_t temp_sensor_config = {
        .range_min = 20,
        .range_max = 50,
    };
    // Install and Enable ONLY ONCE
    ESP_ERROR_CHECK(temperature_sensor_install(&temp_sensor_config, &temp_sensor));
    ESP_ERROR_CHECK(temperature_sensor_enable(temp_sensor));
}

float internal_temperature_read() {
    float temp_c = 0;
    ESP_ERROR_CHECK(temperature_sensor_get_celsius(temp_sensor, &temp_c));
    return temp_c;
}

void task_printTemperature(void *pvParameters) {
    while(1) {
        float temp_c = internal_temperature_read() + get_random(TEMPERATURE_NOISE_MIN, TEMPERATURE_NOISE_MAX);
        printf("Internal temperature: %.2f °C\n", temp_c);

        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}

void app_main(void)
{
    init_temperature_sensor();

    xTaskCreate(&task_printTemperature, "PrintTemperature", 4096, NULL, 5, NULL);
}