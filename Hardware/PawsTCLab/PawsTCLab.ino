#include <stdlib.h>
#include <string.h>

const uint8_t Q1_PIN = 3;
const uint8_t Q2_PIN = 5;
const uint8_t MAX_DUTY = 80;
const uint8_t WARM_DUTY = 25;
const float BOOST_TAPER_START_C = 29.0f;
const float BOOST_TAPER_END_C = 34.0f;
const float TRIP_TEMP_C = 42.0f;
const unsigned long WATCHDOG_MS = 2000;

char line[24];
uint8_t lineLength = 0;
bool overflow = false;
bool fault = false;
uint8_t duty = 0;
float t1 = 0;
float t2 = 0;
unsigned long lastCommand = 0;
unsigned long lastRead = 0;

float readTemp(uint8_t pin) {
  analogRead(pin);  // Let the ADC settle after changing channels.
  unsigned int sum = 0;
  for (uint8_t i = 0; i < 8; ++i) sum += analogRead(pin);
  return sum * (500.0f / (1023.0f * 8.0f)) - 50.0f;
}

void setDuty(uint8_t percent) {
  duty = percent;
  analogWrite(Q1_PIN, (255u * duty + 50u) / 100u);
}

uint8_t dutyLimit() {
  if (fault) return 0;
  if (t1 <= BOOST_TAPER_START_C) return MAX_DUTY;
  if (t1 >= BOOST_TAPER_END_C) return WARM_DUTY;
  const float progress = (t1 - BOOST_TAPER_START_C) / (BOOST_TAPER_END_C - BOOST_TAPER_START_C);
  return (uint8_t)(MAX_DUTY - (MAX_DUTY - WARM_DUTY) * progress);
}

void checkSensors() {
  t1 = readTemp(A0);
  t2 = readTemp(A2);
  if (t1 < 5 || t2 < 5 || t1 >= TRIP_TEMP_C || t2 >= TRIP_TEMP_C) {
    fault = true;
  }
  if (duty > dutyLimit()) setDuty(dutyLimit());
}

void report() {
  Serial.print(F("PAWS-TCLAB-2 "));
  Serial.print(t1, 2);
  Serial.print(' ');
  Serial.print(t2, 2);
  Serial.print(' ');
  Serial.print(duty);
  Serial.print(' ');
  Serial.print(fault ? 1 : 0);
  Serial.print(' ');
  Serial.println(dutyLimit());
}

void handleLine() {
  if (strcmp(line, "READ") == 0) {
    report();
    return;
  }
  if (strcmp(line, "STOP") == 0) {
    setDuty(0);
    report();
    return;
  }
  if (strncmp(line, "Q1 ", 3) == 0) {
    char *end;
    const long requested = strtol(line + 3, &end, 10);
    if (*end == '\0' && end != line + 3 && requested >= 0 && requested <= MAX_DUTY) {
      lastCommand = millis();
      setDuty(min((uint8_t)requested, dutyLimit()));
      report();
      return;
    }
  }
  setDuty(0);
  Serial.println(F("INVALID"));
}

void setup() {
  pinMode(Q1_PIN, OUTPUT);
  pinMode(Q2_PIN, OUTPUT);
  setDuty(0);
  digitalWrite(Q2_PIN, LOW);
  Serial.begin(115200);
  checkSensors();
}

void loop() {
  const unsigned long now = millis();
  if (duty && now - lastCommand >= WATCHDOG_MS) setDuty(0);
  if (now - lastRead >= 50) {
    lastRead = now;
    checkSensors();
  }
  if (!Serial.available()) return;

  const char value = Serial.read();
  if (value == '\r') return;
  if (value == '\n') {
    line[lineLength] = '\0';
    if (overflow) {
      setDuty(0);
      Serial.println(F("INVALID"));
    } else {
      handleLine();
    }
    lineLength = 0;
    overflow = false;
  } else if (lineLength < sizeof(line) - 1 && value != '\0') {
    line[lineLength++] = value;
  } else {
    overflow = true;
  }
}
