#include <SoftwareSerial.h>

#define RX 2
#define TX 3

SoftwareSerial newSerial(RX, TX);

void setup() {
  newSerial.begin(9600);
}

void loop() {
  newSerial.write(12);
  newSerial.println("aa");
  delay(1000);
}
