#include <stdio.h>
#include <string.h>
#include <inttypes.h>

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "mqtt_client.h"
#include "nvs_flash.h"
#include <stdbool.h>
#include <stdlib.h>
#include "cJSON.h"
#include "driver/temperature_sensor.h"
#include "esp_err.h"


// CUSTOMIZE!
//Change with your own credentials
#define WIFI_SSID          "INSSTERD SSID"
#define WIFI_PASSWORD      "INSERT PASSWORD"

// CUSTOMIZE!
// Change with your broker's credentials
#define MQTT_BROKER_URI     "INSERT URI"
#define MQTT_USERNAME      "iot2020" 
#define MQTT_PASSWORD      "mqtt2020*"
//#define MQTT_BROKER_URI     "mqtt://1.1.1.1:1883"
//#define MQTT_USERNAME      "test" 
//#define MQTT_PASSWORD      "test*"

const char *TOPIC_TEMP      = "esp32/temp";
const char *TOPIC_COMMAND   = "esp32/commands";

#define ID_MY "MyName"


static const char *TAG = "ESP32_MQTT_SKETCH";

static EventGroupHandle_t wifi_event_group;
static const int WIFI_CONNECTED_BIT = BIT0;

static esp_mqtt_client_handle_t mqtt_client = NULL;

typedef struct {
    char id[32];
    float temperature;
} json_temp_t;

typedef struct {
    float interval;
} json_command_t;

// ms
static int publish_interval = 10000;
static float avg_temp = 0.0;


/* ---------------- Wi-Fi management ---------------- */

static void wifi_event_handler(void *arg,
                               esp_event_base_t event_base,
                               int32_t event_id,
                               void *event_data)
{
    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        ESP_LOGI(TAG, "Wi-Fi started, connecting...");
        esp_wifi_connect();
    } else if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        ESP_LOGW(TAG, "Wi-Fi disconnected, retrying...");
        xEventGroupClearBits(wifi_event_group, WIFI_CONNECTED_BIT);
        esp_wifi_connect();
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *event = (ip_event_got_ip_t *)event_data;
        ESP_LOGI(TAG, "Got IP: " IPSTR, IP2STR(&event->ip_info.ip));
        xEventGroupSetBits(wifi_event_group, WIFI_CONNECTED_BIT);
    }
}

static void wifi_init_sta(void)
{
    wifi_event_group = xEventGroupCreate();

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT,
                                               ESP_EVENT_ANY_ID,
                                               &wifi_event_handler,
                                               NULL));

    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT,
                                               IP_EVENT_STA_GOT_IP,
                                               &wifi_event_handler,
                                               NULL));

    wifi_config_t wifi_config = { 0 };

    strncpy((char *)wifi_config.sta.ssid,
            WIFI_SSID,
            sizeof(wifi_config.sta.ssid) - 1);

    strncpy((char *)wifi_config.sta.password,
            WIFI_PASSWORD,
            sizeof(wifi_config.sta.password) - 1);

    wifi_config.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi_config));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "Waiting for Wi-Fi connection...");
    xEventGroupWaitBits(wifi_event_group,
                        WIFI_CONNECTED_BIT,
                        pdFALSE,
                        pdTRUE,
                        portMAX_DELAY);
}


/* ---------------- Helper functions ---------------- */

float get_internal_temperature(void)
{
    static temperature_sensor_handle_t temp_handle = NULL;

    if (temp_handle == NULL) {
        temperature_sensor_config_t cfg = {
            .range_min = 10,
            .range_max = 50,
        };

        if (temperature_sensor_install(&cfg, &temp_handle) != ESP_OK) {
            return -1000.0; // error value
        }

        if (temperature_sensor_enable(temp_handle) != ESP_OK) {
            return -1000.0;
        }
    }

    float temp = 0;
    if (temperature_sensor_get_celsius(temp_handle, &temp) != ESP_OK) {
        return -1000.0;
    }

    return temp;
}


char* create_json(float temperature)
{
    // Create JSON object
    cJSON *root = cJSON_CreateObject();

    // Customize!
    cJSON_AddStringToObject(root, "id", ID_MY);
    cJSON_AddNumberToObject(root, "value", temperature);

    char *json_string = cJSON_PrintUnformatted(root);

    cJSON_Delete(root);

    return json_string; 
}


// CUSTOMIZE!
bool parse_json_temp(const char *json_str, json_temp_t *out)
{
    if (!json_str || !out) return false;

    cJSON *root = cJSON_Parse(json_str);
    if (root == NULL) return false;

    cJSON *id           = cJSON_GetObjectItem(root, "id");
    cJSON *temperature  = cJSON_GetObjectItem(root, "value");

    if (cJSON_IsString(id) && id->valuestring) {
        snprintf(out->id, sizeof(out->id), "%s", id->valuestring);
    } else {
        cJSON_Delete(root);
        return false;
    }

    if (cJSON_IsNumber(temperature)) {
        out->temperature = temperature->valuedouble;
    } else {
        cJSON_Delete(root);
        return false;
    }

    cJSON_Delete(root);
    return true;
}

bool parse_json_command(const char *json_str, json_command_t *out)
{
    if (!json_str || !out) return false;

    cJSON *root = cJSON_Parse(json_str);
    if (root == NULL) return false;

    cJSON *new_interval  = cJSON_GetObjectItem(root, "interval");

    if (cJSON_IsNumber(new_interval)) {
        out->interval = new_interval->valuedouble;
    } else {
        cJSON_Delete(root);
        return false;
    }

    cJSON_Delete(root);
    return true;
}


// CUSTOMIZE!
static void handle_incoming_data(const char *topic, int topic_len, const char *data, int data_len)
{
    // handle temp
    
    if (topic_len == strlen(TOPIC_TEMP) && strncmp(topic, TOPIC_TEMP, topic_len) == 0) {

        printf("Received temp data.");

        char *buf = calloc(1, data_len + 1);
        if (buf == NULL) {
            ESP_LOGE(TAG, "Memory allocation failed");
            return;
        }

        memcpy(buf, data, data_len);
        buf[data_len] = '\0';

        ESP_LOGI(TAG, "Received JSON: %s", buf);

        json_temp_t parsed;

        if (parse_json_temp(buf, &parsed)) {
            printf("Id: %s\n", parsed.id);
            printf("Temp: %.2f\n", parsed.temperature);

            if (strcmp(parsed.id, ID_MY) == 0) {
                printf("Received own message, ignoring...\n");
            } else {
                avg_temp = 0.5 * avg_temp + 0.5 * parsed.temperature;
                printf("Avg temp: %.2f\n", avg_temp);
            }
        } else {
            printf("Errore parsing JSON\n");
        }

        free(buf);

    } else if (topic_len == strlen(TOPIC_COMMAND) && strncmp(topic, TOPIC_COMMAND, topic_len) == 0) {
        printf("Received command data: %.*s\n", topic_len, topic);
    
        char *buf = calloc(1, data_len + 1);
        if (buf == NULL) {
            ESP_LOGE(TAG, "Memory allocation failed");
            return;
        }

        memcpy(buf, data, data_len);
        buf[data_len] = '\0';

        ESP_LOGI(TAG, "Received JSON: %s", buf);

        json_command_t parsed;

        if (parse_json_command(buf, &parsed)) {
            printf("New interval: %.2f\n", parsed.interval);

            publish_interval = (int)parsed.interval;
            printf("Updated publish interval: %d\n", publish_interval);
        } else {
            printf("Errore parsing JSON\n");
        }

        free(buf);

    } else {
        printf("Received data on unknown topic: %.*s\n", topic_len, topic);
    }
}



/* ---------------- MQTT management ---------------- */

static void mqtt_event_handler(void *handler_args,
                               esp_event_base_t base,
                               int32_t event_id,
                               void *event_data)
{
    esp_mqtt_event_handle_t event = (esp_mqtt_event_handle_t)event_data;
    esp_mqtt_client_handle_t client = event->client;
    switch ((esp_mqtt_event_id_t)event_id) {
        case MQTT_EVENT_CONNECTED:
            ESP_LOGI(TAG, "MQTT connected");
            break;

        case MQTT_EVENT_DISCONNECTED:
            ESP_LOGW(TAG, "MQTT disconnected");
            break;

        case MQTT_EVENT_SUBSCRIBED:
            ESP_LOGI(TAG, "Subscribed to topic, msg_id=%d", event->msg_id);
            break;

        case MQTT_EVENT_PUBLISHED:
            ESP_LOGI(TAG, "Published message, msg_id=%d", event->msg_id);
            break;

        case MQTT_EVENT_DATA:
            ESP_LOGI(TAG, "Incoming topic: %.*s", event->topic_len, event->topic);
            handle_incoming_data(event->topic, event->topic_len, event->data, event->data_len);
            break;

        case MQTT_EVENT_ERROR:
            ESP_LOGE(TAG, "MQTT event error");
            break;

        default:
            break;
    }
}



static void mqtt_start(void)
{
    esp_mqtt_client_config_t mqtt_cfg = {
        .broker.address.uri = MQTT_BROKER_URI,
        .credentials.username = MQTT_USERNAME,
        .credentials.authentication.password = MQTT_PASSWORD,
    };

    mqtt_client = esp_mqtt_client_init(&mqtt_cfg);
    ESP_ERROR_CHECK(esp_mqtt_client_register_event(mqtt_client,
                                                   ESP_EVENT_ANY_ID,
                                                   mqtt_event_handler,
                                                   NULL));
    ESP_ERROR_CHECK(esp_mqtt_client_start(mqtt_client));
}



/* ---------------- Tasks ---------------- */

void task_main(void *pvParameters) {
    while(1) {
        float temp_c = get_internal_temperature();
        printf("Internal temperature: %.2f °C\n", temp_c);
        
        // publish temp
        
        char *payload = create_json(temp_c);
        
        esp_mqtt_client_publish(mqtt_client, TOPIC_TEMP, payload, 0, 1, 0);

        // subscribe temp

        esp_mqtt_client_subscribe(mqtt_client, TOPIC_TEMP, 1);

        // subscribe commands

        esp_mqtt_client_subscribe(mqtt_client, TOPIC_COMMAND, 1);


        vTaskDelay(pdMS_TO_TICKS(publish_interval));
    }
}



/* ---------------- Main ---------------- */

void app_main(void)
{
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);

    wifi_init_sta();
    mqtt_start();

    xTaskCreate(&task_main, "taskMain", 4096, NULL, 5, NULL);

}