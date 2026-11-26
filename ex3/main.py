from time import sleep
import esp32
import random
import uasyncio as asyncio



MODE_TRAINING = 0
MODE_INFERENCE = 1
current_mode = MODE_TRAINING


print("Starting... press Ctrl+C to stop")



def readTemperature():
	temp = esp32.mcu_temperature()
	noise = random.random() * 10 - 5
	return temp + noise



async def task1():
	while True:
		
		temp = readTemperature()
		print(temp)

		sleep(2)
		await asyncio.sleep(1)


async def task2():
	while True:
		
		temp = readTemperature()
		print("Hello World")

		sleep(2)
		await asyncio.sleep(2)



async def main():
	try:
		asyncio.create_task(task1())
		asyncio.create_task(task2())
		while True:
			await asyncio.sleep(10)
	except KeyboardInterrupt:
		print("Stopped")

asyncio.run(main())