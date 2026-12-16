// Prints the real memory sizes of this EE02 board every few seconds.
void setup() {
  Serial.begin(115200);
}

void loop() {
  delay(3000);
  Serial.printf("Flash chip:  %u MB\n", ESP.getFlashChipSize() / (1024 * 1024));
  Serial.printf("PSRAM:       %u bytes (%.1f MB), free %u\n",
                ESP.getPsramSize(), ESP.getPsramSize() / 1048576.0, ESP.getFreePsram());
  Serial.printf("Internal heap: %u free of %u\n", ESP.getFreeHeap(), ESP.getHeapSize());
  Serial.printf("App partition: sketch %u, free app space %u\n\n",
                ESP.getSketchSize(), ESP.getFreeSketchSpace());
}
