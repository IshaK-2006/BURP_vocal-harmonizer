const int NUM_PADS = 4;
const int pins[NUM_PADS] = {2, 3, 4, 5};

void setup() {
  for (int i = 0; i < NUM_PADS; i++) pinMode(pins[i], INPUT);
  Serial.begin(9600);
  Serial.println("4PAD");
}

void loop() {
  for (int i = 0; i < NUM_PADS; i++) {
    Serial.print(digitalRead(pins[i]));
    if (i < NUM_PADS - 1) Serial.print(",");
  }
  Serial.println();
  delay(20);
}
