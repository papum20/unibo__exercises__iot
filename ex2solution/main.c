#include <stdio.h>
#include <math.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_system.h"
#include <stdint.h>
#include "esp_random.h"
#include "driver/gpio.h"
#include "driver/rmt_tx.h"
#include "led_strip.h"
#include "esp_timer.h"
#include "esp_log.h"

#include "driver/temperature_sensor.h"

#define LED_GPIO GPIO_NUM_2

#define MODE_TRAINING   0
#define MODE_INFERENCE  1
#define MAX_HISTORY             100
#define ANOMALY_THRESHOLD   -100000


#define PERIOD_TRAINING     60
#define PERIOD_INFERENCE    10
#define PERIOD_DRIFT_COMPUTE 30
#define SENSING_INTERVAL    2
#define MAX_NOISE   20.0

static const char *TAG = "ACTUATOR";


int current_mode;
float humidity;
float history[MAX_HISTORY];
float mean;
float variance;
double drift;
int num_sample = 0;
int num_sample_drift = 0;


TaskHandle_t sensingTaskHandle;
TaskHandle_t switchTaskHandle;
TaskHandle_t processTaskHandle;
TaskHandle_t controllerTaskHandle;
TaskHandle_t actuatorTaskHandle;

QueueHandle_t senseQueue;
SemaphoreHandle_t modeMutex;
SemaphoreHandle_t historyMutex;
SemaphoreHandle_t statMutex;
SemaphoreHandle_t driftMutex;

temperature_sensor_handle_t temp_sensor = NULL;
temperature_sensor_config_t temp_sensor_config = {
        .range_min = 20,
        .range_max = 50,
    };

void recomputeMean() {
    float diff = 0;

    xSemaphoreTake(historyMutex, portMAX_DELAY);
    xSemaphoreTake(statMutex, portMAX_DELAY);
    
    mean = 0;
    variance = 0;

    for (volatile int i=0; i<num_sample; i++)
        mean += history[i];
    mean = mean / num_sample;

    for (int i = 0; i < num_sample; i++) {
        diff = history[i] - mean;
        variance += diff * diff;
    }

    variance = variance / num_sample;

    xSemaphoreGive(historyMutex);
    xSemaphoreGive(statMutex);
    printf("[SWITCH Task] New (mean,variance) values: (%f,%f)\n",mean,variance);
}


void switch_mode(void *pvParameters) {
    TickType_t lastWakeTime = xTaskGetTickCount();
    const TickType_t period_Training = pdMS_TO_TICKS(PERIOD_TRAINING * 1000);
    const TickType_t period_Inference = pdMS_TO_TICKS(PERIOD_INFERENCE * 1000);
    TickType_t period = period_Training;
    while (1)
    {
        vTaskDelayUntil(&lastWakeTime, period);

        xSemaphoreTake(modeMutex, portMAX_DELAY);
        if (current_mode == MODE_TRAINING) {
            current_mode = MODE_INFERENCE;
            xSemaphoreGive(modeMutex);
            period = period_Inference;
            recomputeMean();
            printf("[SWITCH Task] Training -> Inference \n");
        } else {
            current_mode = MODE_TRAINING;
            xSemaphoreGive(modeMutex);
            xSemaphoreTake(historyMutex, portMAX_DELAY);
            num_sample = 0;
            xSemaphoreGive(historyMutex);
            period = period_Training;
            printf("[SWITCH Task] Inference -> Training \n");   
        }
    }
}


void read_sensor(void *pvParameters)
{   
    TickType_t lastWakeTime = xTaskGetTickCount();
    const TickType_t period = pdMS_TO_TICKS(SENSING_INTERVAL * 1000);
    
    int64_t start_us = esp_timer_get_time();
    int64_t expected_time_us = start_us;
    float noise = 0;

    while (1) {
        noise = (esp_random() / (float)UINT32_MAX) * MAX_NOISE;
        ESP_ERROR_CHECK(temperature_sensor_get_celsius(temp_sensor, &humidity));
        humidity += noise;
        printf("[SENSE Task] New Humidity value: %f\n", humidity);
        xQueueSend(senseQueue,&humidity,portMAX_DELAY);
        vTaskDelayUntil(&lastWakeTime, period);
        
        expected_time_us += (int64_t) SENSING_INTERVAL * 1000000;
        int64_t actual_time_us = esp_timer_get_time();
        int64_t drift_us = actual_time_us - expected_time_us;
        xSemaphoreTake(driftMutex, portMAX_DELAY);
        drift += (double)drift_us / 1000000.0;
        num_sample_drift +=1;
        xSemaphoreGive(driftMutex);
    }
}

void process_sensor(void *pvParameters)
{   
    float receivedValue;
    float anomalyDistance;
    int mode;

    while (1) {
        xQueueReceive(senseQueue,&receivedValue,portMAX_DELAY);
        printf("[PROCESS Task] Received value %f\n", receivedValue);
        xSemaphoreTake(modeMutex, portMAX_DELAY);
        mode = current_mode; 
        xSemaphoreGive(modeMutex);
        if (mode == MODE_TRAINING) {
            xSemaphoreTake(historyMutex, portMAX_DELAY);
            history[num_sample] = receivedValue;
            num_sample = (num_sample + 1) % MAX_HISTORY;
            xSemaphoreGive(historyMutex);
        } else {
            xSemaphoreTake(statMutex, portMAX_DELAY);
            if (receivedValue > mean)
                anomalyDistance = (receivedValue - mean) / sqrt(variance);
            else
                anomalyDistance = (mean - receivedValue) / sqrt(variance);
            xSemaphoreGive(statMutex);
            printf("[PROCESS Task] Computed Anomaly distance: %f\n",anomalyDistance);
            if (anomalyDistance > ANOMALY_THRESHOLD) 
                xTaskNotify(actuatorTaskHandle, 0, eNoAction);
    
        }
    }
}


void time_controller(void *pvParameters)
{  
    TickType_t lastWakeTime = xTaskGetTickCount();
    const TickType_t period = pdMS_TO_TICKS(PERIOD_DRIFT_COMPUTE * 1000);

    while (1) {
        vTaskDelayUntil(&lastWakeTime, period);  
        xSemaphoreTake(driftMutex, portMAX_DELAY);
        drift = drift / num_sample_drift;
        num_sample_drift = 0;
        printf("[DRIFT_MONITOR Task] Current drift: %f \n",drift);
        xSemaphoreGive(driftMutex);

        
    }

}


void anomaly_actuator(void *pvParameters)
{  
    while (1) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        ESP_LOGW(TAG, "Anomaly detected");
    }

}


void app_main(void)
{       

   

    ESP_ERROR_CHECK(temperature_sensor_install(&temp_sensor_config, &temp_sensor));
    ESP_ERROR_CHECK(temperature_sensor_enable(temp_sensor));
   

    current_mode = MODE_TRAINING;
    senseQueue = xQueueCreate(50, sizeof(float));
    modeMutex = xSemaphoreCreateMutex();
    historyMutex = xSemaphoreCreateMutex();
    statMutex = xSemaphoreCreateMutex();
    driftMutex = xSemaphoreCreateMutex();

    xTaskCreate(read_sensor, "sensing", 2048, NULL, 1, &sensingTaskHandle);
    xTaskCreate(switch_mode, "mode_controller", 2048, NULL, 1, &switchTaskHandle);
    xTaskCreate(process_sensor, "processor", 2048, NULL, 1, &processTaskHandle);
    xTaskCreate(time_controller, "time_controller", 2048, NULL, 1, &controllerTaskHandle);
    xTaskCreate(anomaly_actuator, "anomaly", 2048, NULL, 1, &actuatorTaskHandle);
    
    //xTaskCreate(print_task1, "print_task1", 2048, NULL, 1, &sensingTaskHandle);
       
}

