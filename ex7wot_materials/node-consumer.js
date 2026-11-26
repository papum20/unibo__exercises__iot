const { Servient } = require("@node-wot/core");
const HttpClientFactory = require("@node-wot/binding-http").HttpClientFactory;
const fetch = require("node-fetch");

const servient = new Servient();
servient.addClientFactory(new HttpClientFactory());

servient.start().then(async (WoT) => {
  
  console.log("Consumer started");
  // Fetch TD from URL
  const response = await fetch("http://localhost:8081/led");
  const td = await response.json();

  // Consume the Thing
  const led = await WoT.consume(td);

  // Read properties
  const state = await led.readProperty("state");
  console.log("Initial state:", await state.value());

  const brightness = await led.readProperty("brightness");
  console.log("Initial brightness:", await brightness.value());

  // Write property
  await led.writeProperty("state", true);
  console.log("LED turned ON");

  // Invoke actions
  await led.invokeAction("setBrightness", 90);
  console.log("Brightness set to 90");

  const brightnessNew = await led.readProperty("brightness");
  console.log("New brightness (expected 90):", await brightnessNew.value());



  // Subscribe to event
  await led.subscribeEvent("overheated", async (data) => {
    console.log("LED Overhead Event received!");
    await led.invokeAction("toggle");
    console.log("LED toggled");
  });

}).catch(console.error);


 