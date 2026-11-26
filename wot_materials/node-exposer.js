const { Servient } = require("@node-wot/core");
const HttpServer = require("@node-wot/binding-http").HttpServer;

const servient = new Servient();
servient.addServer(new HttpServer({ port: 8081 }));

servient.start().then(async (WoT) => {
  const thing = await WoT.produce({
    title: "LED",
    description: "A smart LED with state, brightness, and events",
    properties: {
      state: {
        type: "boolean",
        description: "LED on/off state",
        readOnly: false
      },
      brightness: {
        type: "integer",
        description: "Brightness level (0-100)",
        minimum: 0,
        maximum: 100,
        readOnly: false
      }
    },
    actions: {
      toggle: {
        description: "Switch LED on/off"
      },
      setBrightness: {
        description: "Set brightness level",
        input: {
          type: "integer",
          minimum: 0,
          maximum: 100
        }
      }
    },
    events: {
      overheated: {
        description: "LED temperature too high",
        data: {
          type: "string"
        }
      }
    }
  });

  let state = false;
  let brightness = 50;

  thing.setPropertyReadHandler("state", async () => state);
  thing.setPropertyReadHandler("brightness", async () => brightness);

  thing.setPropertyWriteHandler("state", async (value) => {
    const newValue = typeof value?.value === "function" ? await value.value() : value;
    state = Boolean(newValue);
    console.log(`LED state set to: ${state}`);
  });

  thing.setPropertyWriteHandler("brightness", async (value) => {
    const newValue = typeof value?.value === "function" ? await value.value() : value;
    brightness = Number(newValue);
    console.log(`Brightness set to: ${brightness}`);
  });

  thing.setActionHandler("toggle", async () => {
    state = !state;
    console.log(`LED toggled: ${state}`);
    return state;
  });

  thing.setActionHandler("setBrightness", async (input) => {
    const newValue = typeof input?.value === "function" ? await input.value() : input;
    brightness = Number(newValue);
    console.log(`Brightness changed to: ${brightness}`);
    return brightness;
  });

  await thing.expose();
  console.log("LED Thing exposed at http://localhost:8081/led");
  
  setInterval(() => {
    if (state && brightness > 80) {
      thing.emitEvent("overheated", "LED is too hot!");
      console.log("Event emitted: overheated");
    }
  }, 5000);
}).catch(console.error);