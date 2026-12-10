# Individual Work: Clinic Appointment Booking - Design Documents

Scope: the individual work uses the Lab 6 method with an own theme. Section 1 is the whole-system design document and Section 2 is the feature design document for slot booking. The Lab 6 brief asks for `SYSTEM-DESIGN.md`, but the presentation rules require one `README.md`, so both documents are in this file.

---

## 1. Whole-system design document

### 1.1 Problem and scope

A patient of a private clinic in Chișinău books an appointment by phone. In the morning the reception line is busy, and two receptionists can give the same time to two patients. **Clinic Appointment Booking must let a patient book a free slot with a doctor online, must confirm the booking only after it is saved, and must never give one slot to two patients.**

**Product promise:**

> **Clinic Appointment Booking** helps a **patient of a partner clinic** **book a free appointment with a doctor without a phone call**, so that **they get a confirmed time in one minute and the clinic never books one slot twice**.

| Item | Statement |
| ---- | --------- |
| Actor | Patient: finds free slots, books, reads, and cancels own appointments |
| Actor | Receptionist: manages the doctor schedules of one clinic and books for patients who call |
| External system | Identity Provider: signs the Patient in with a one-time SMS code and the Receptionist with a password; issues the access token |
| External system | SMS Provider: sends the confirmation, cancellation, and reminder SMS |
| Goal 1 | Show the free slots by specialty, clinic, doctor, and date |
| Goal 2 | Book and cancel an appointment, with a confirmation SMS and a reminder 24 hours before |
| Goal 3 | Let the Receptionist open schedules and book for a Patient by phone |
| Non-goal | Payments, insurance referrals, or prices |
| Non-goal | Medical records, diagnoses, or video consultations |
| Non-goal | Clinics that also keep a second schedule outside this system |
| Constraint | Slot length is fixed per doctor: 15, 20, or 30 minutes |
| Constraint | Each day at 08:00, the slots of the day 14 days ahead open |
| Constraint | A Patient has at most 3 future confirmed appointments |
| Constraint | Stored Patient data: name and phone number only; no reason for the visit |

### 1.2 Functional requirements

#### MUST

- Show a slot as free only if no confirmed appointment exists for that doctor and start time.
- Report a booking as successful only after the Booking Database confirms the write.
- Return the first result for a repeated booking request with the same `Idempotency-Key`, and create no second appointment.
- Let a Patient cancel up to 2 hours before the start time; the slot is then free again.
- Send a confirmation SMS after each confirmed booking, and a reminder 24 hours before the start time.
- Select appointments only by the owner in the verified access token. A Receptionist sees only the appointments of their own clinic.

#### SHOULD

- The free-slot list can be up to 30 seconds old. The booking always checks the slot again.

#### MUST NOT

- Confirm two appointments for the same doctor and start time.
- Send an SMS for a booking that the Booking Database did not confirm.
- Show or change another Patient's appointments, or show that they exist.
- Store a diagnosis or a reason for the visit.

### 1.3 Quality and workload

```text
slot reads per day = bookings per day x slot reads per booking
                   = 2,500 x 10
                   = 25,000 reads/day

morning read rate  = (slot reads per day x morning share) / (2 h x 3,600 s)
                   = (25,000 x 0.30) / 7,200 s
                   = 7,500 / 7,200 s
                   = 1.0417 -> 1.04 reads/s

08:00 booking burst = (popular doctors x Patients per doctor) / 60 s
                    = (20 x 50) / 60 s
                    = 1,000 / 60 s
                    = 16.6667 -> 16.67 bookings/s

08:00 read burst    = (1,000 Patients x 3 list refreshes) / 60 s
                    = 3,000 / 60 s
                    = 50 reads/s

availability time   = 30 days x 14 h x 60 min
                    = 25,200 min
downtime budget     = 25,200 min x (1 - 0.995)
                    = 126 min
```

| Target | Measure and target | Operating condition |
| ------ | ------------------ | ------------------- |
| LAT-1 | Free-slot list p95 latency <= 1 s, measured on the Client | Up to 50 reads/s in the 08:00 burst, over 30 days |
| LAT-2 | Booking p95 latency <= 2 s, measured on the Client, until the Patient sees "Confirmed" or "Slot taken" | Up to 16.67 bookings/s in the 08:00 burst |
| Availability | 99.5% of minutes from 07:00 to 21:00 are usable; downtime budget 126 min | One external check per minute reads the free slots within 3 s; 30 days |
| CON-1 | 0 slots with two confirmed appointments | All clinics, all days, including the 08:00 burst |
| CON-2 | 100% of reads of own appointments after a confirmed change include the change | Same Patient, any device |
| SMS-1 | 95% of confirmation SMS accepted by the SMS Provider within 60 s of the booking | SMS Provider healthy |

| Assumption | Source | Status |
| ---------- | ------ | ------ |
| 20 partner clinics, 200 doctors, 16 slots per doctor per day: 200 x 16 = 3,200 slots/day | Own estimate for a first city | No clinic signed |
| 2,500 online bookings per day, 10 slot reads per booking, 30% of reads from 08:00 to 10:00 | Own estimate | Demand not measured |
| 20 popular doctors, 50 Patients each in the first minute after 08:00 | Own estimate | Not measured; drives LAT-2 and CON-1 |
| SMS per month: ((2,500 confirmations + 2,500 reminders) + 250 cancellations) x 30 = 157,500 | Own estimate, 10% cancellations | SMS price not known |

### 1.4 Architecture

**System View**

```mermaid
flowchart LR
    patient["Patient<br/>[Person]"]
    reception["Receptionist<br/>[Person]"]
    booking["Clinic Appointment Booking<br/>[Software System]<br/>Shows free slots, books and cancels appointments"]
    identity["Identity Provider<br/>[External System]"]
    sms["SMS Provider<br/>[External System]"]

    patient -->|"Finds free slots, books, cancels"| booking
    reception -->|"Opens schedules, books for callers"| booking
    patient -->|"Signs in with an SMS code"| identity
    reception -->|"Signs in"| identity
    booking -->|"Reads the public keys that verify access tokens"| identity
    booking -->|"Sends confirmation, cancellation, and reminder SMS"| sms
    sms -->|"Delivers SMS"| patient
```

**Container View (overview)**

```mermaid
flowchart LR
    patient["Patient<br/>[Person]"]
    reception["Receptionist<br/>[Person]"]
    identity["Identity Provider<br/>[External System]"]
    sms["SMS Provider<br/>[External System]"]

    subgraph booking["Clinic Appointment Booking"]
        app["Patient App<br/>Mobile and web"]
        console["Reception Console<br/>Web app"]
        lb["Load Balancer"]
        api["Booking API<br/>2 ready instances"]
        db[("Booking Database<br/>PostgreSQL, 1 leader, 1 standby")]
        worker["Notification Worker"]

        app -->|"Sends reads and bookings with the access token"| lb
        console -->|"Sends schedule changes and bookings"| lb
        lb -->|"Selects a ready instance"| api
        api -->|"Reads slots, writes appointments and outbox messages in one transaction"| db
        worker -->|"Reads due outbox messages, marks them sent"| db
    end

    patient -->|"Books"| app
    reception -->|"Manages schedules"| console
    app -->|"Signs the Patient in"| identity
    console -->|"Signs the Receptionist in"| identity
    api -->|"Reads token public keys"| identity
    worker -->|"Sends SMS with server credentials"| sms
```

| Container | Responsibility |
| --------- | -------------- |
| Patient App | Shows free slots and own appointments; sends a booking with an `Idempotency-Key`; keeps the access token |
| Reception Console | Opens and closes doctor schedules; books and cancels for Patients of the same clinic |
| Load Balancer | Sends each request to a ready Booking API instance |
| Booking API | Verifies the token, checks ownership and limits, writes appointments and their outbox messages |
| Booking Database | Keeps schedules, appointments, idempotency records, and the outbox; enforces one confirmed appointment per slot |
| Notification Worker | Sends due outbox messages to the SMS Provider and retries; the only holder of the SMS credentials |

| Important state | Record that settles the state | Does not settle the state |
| --------------- | ----------------------------- | ------------------------- |
| Who has a slot | `Appointment` with `status = confirmed`, unique on (`doctor_id`, `slot_start`) | The free-slot list on the screen, the SMS |
| Result of a booking request | `IdempotencyRecord` (`patient_id`, `key`, `appointment_id`, `response_code`) | Booking API memory |
| An SMS that must be sent | `OutboxMessage` (`status`, `send_after`, `attempts`) | Notification Worker memory |

### 1.5 Main flow and failures

Journey: sign in, find a free cardiology slot, book it, get the SMS.

```mermaid
sequenceDiagram
    actor Patient
    participant Identity as Identity Provider
    participant Booking as Clinic Appointment Booking
    participant SMS as SMS Provider

    Patient->>Identity: Sign in with an SMS code
    Identity-->>Patient: Access token
    Patient->>Booking: Read free cardiology slots, 2026-12-17
    Booking-->>Patient: Free slots by doctor and clinic
    Patient->>Booking: Book Dr. X, 2026-12-17 10:20, Idempotency-Key K1
    Booking->>Booking: Save the appointment and the SMS message in one transaction
    Booking-->>Patient: Confirmed
    Booking->>SMS: Send confirmation SMS
    SMS-->>Patient: SMS "Confirmed: Dr. X, 17 Dec 10:20"
```

**Success point:** the Booking Database confirms the `Appointment` row. Before that point the Patient App does not show "Confirmed." The SMS comes after the success point and is not part of it.

**Dependency failure: the SMS Provider stops for 3 hours.** Booking, cancellation, and the free-slot list continue to work, and the Patient App shows "Confirmed" and the appointment in the list. The outbox keeps the messages, and the Notification Worker retries with a growing delay up to 15 minutes. When the provider is back, the Worker sends the waiting confirmations. A reminder whose appointment already started is not sent. A Patient who did not get an SMS still sees the appointment in the app.

### 1.6 Solutions and decision

| Solution | Approach | Benefit | Cost or risk | Requirement fit |
| -------- | -------- | ------- | ------------ | --------------- |
| A. One database with an outbox | The Booking API writes the appointment and the outbox message in one transaction. The Notification Worker reads the outbox from the same Booking Database. | An SMS exists only for a confirmed booking, and a confirmed booking always has its SMS message. One store to operate. | The Worker reads the database every 5 s. The Booking Database is the single source for bookings and messages. | CON-1: unique index. SMS-1: 5 s read interval plus send time. Load: 50 reads/s and 16.67 bookings/s fit one PostgreSQL leader. |
| B. Message broker and a Notification Service | The Booking API saves the appointment and then publishes an event to a broker (for example RabbitMQ). A Notification Service with its own store consumes the event and sends the SMS. | The SMS part is separate and can serve other products later. No database reads for the outbox. | A stop between the save and the publish loses the SMS; a stop between the publish and a failed save sends an SMS for a booking that does not exist. Fixing that needs an outbox anyway. Two more containers to operate. | CON-1: same. The "MUST NOT send an SMS for an unconfirmed booking" rule needs extra design. |

**Decision: A.** Deciding reason: the rule "no SMS for an unconfirmed booking" and the confirmation SMS for every booking both follow from one transaction, and the load is too small to need a broker. Negative consequence: the Notification Worker adds a read every 5 s to the only database, and a confirmation SMS can wait up to 5 s before the send starts.

### 1.7 Risks and open questions

| Risk | Effect | Response | Owner |
| ---- | ------ | -------- | ----- |
| A clinic also books by phone in its old schedule | Two Patients come for one slot; CON-1 is broken outside the system | Contract condition: the clinic uses only this system; the Reception Console is the phone booking tool | Product owner |
| A booking shows which specialty a Patient visits; this is health-related personal data | Legal risk under the personal data protection law of the Republic of Moldova | Store only name and phone, no reason for the visit; SMS text without the specialty; legal review before launch | Product owner |
| The Booking Database leader stops | No bookings until the standby takes over | Automatic failover to the standby; measure the failover time against the 126-minute budget | Platform engineer |

| Open question | Next action | Owner | Answer needed |
| ------------- | ----------- | ----- | ------------- |
| What does one SMS cost, and does the clinic or the product pay for it? | Get offers from 2 SMS Providers for 157,500 SMS per month | Product owner | Before the contract with the first clinic |
| Are 50 Patients per popular doctor at 08:00 real? | Ask 3 clinics for the number of morning calls for their most-booked doctors | Product owner | Before the load test for LAT-2 |

---

## 2. Feature design document: slot booking

### 2.1 Problem and bounds

At 08:00 the slots of a popular doctor open, and about 50 Patients try to book 16 slots in the same minute. Mobile networks lose responses, and a Patient who sees no answer taps "Book" again. **The booking must give each slot to exactly one Patient, must make a repeated request safe, and must keep the confirmation SMS in step with the booking.**

Bounds: the booking request from the Patient App to the confirmed appointment and its outbox message. Cancellation, schedule changes, and the SMS send by the Notification Worker keep the rules of Section 1.

**Why this feature needs a medium-level design:** the booking crosses the Patient App, the Booking API, the Booking Database, and, through the outbox, the SMS Provider. Two concurrent requests and a lost response are not visible in one container. The choice between a database rule and a separate lock changes what the Patient sees in the 08:00 burst.

### 2.2 Functional requirements

#### MUST

- Accept a booking only for a slot that exists in the doctor schedule, starts in the future, and has no confirmed appointment.
- Accept a booking only if the Patient has fewer than 3 future confirmed appointments, also when two bookings of the same Patient arrive at the same time.
- Save the appointment, the `IdempotencyRecord`, and the confirmation `OutboxMessage` in one transaction.
- For a repeated request with the same Patient and `Idempotency-Key` within 24 hours, return the saved response and change nothing.
- Answer "Slot taken" with the next 3 free slots of the same doctor when the slot has a confirmed appointment.

#### MUST NOT

- Confirm two appointments for one doctor and start time.
- Accept the same `Idempotency-Key` with a different slot; answer "Key reused" instead.
- Hold a slot for a Patient who did not confirm.

### 2.3 Quality targets

```text
burst attempts per slot = Patients per doctor / slots per doctor
                        = 50 / 16
                        = 3.125 -> 3.13 attempts per slot

rejected attempts       = Patients per doctor - slots per doctor
                        = 50 - 16
                        = 34 "Slot taken" answers per popular doctor
```

| ID | Target | Condition |
| -- | ------ | --------- |
| BOOK-1 | 0 slots with two confirmed appointments, checked by a daily query | All clinics, including the 08:00 burst |
| BOOK-2 | 100% of repeated requests with the same key within 24 h return the first response and create no second appointment or SMS message | Any network loss or Booking API stop after the commit |
| BOOK-3 | Booking p95 <= 2 s on the Client, for "Confirmed" and "Slot taken" | 16.67 bookings/s, 3.13 attempts per slot |

### 2.4 Container View and contracts

```mermaid
flowchart LR
    patient["Patient<br/>[Person]"]

    subgraph booking["Clinic Appointment Booking: slot booking"]
        app["Patient App"]
        api["Booking API<br/>2 instances"]
        db[("Booking Database<br/>Appointment, IdempotencyRecord, OutboxMessage, Patient")]
        worker["Notification Worker"]

        app -->|"POST /appointments with Idempotency-Key"| api
        api -->|"One transaction: lock Patient, insert Appointment, IdempotencyRecord, OutboxMessage"| db
        worker -->|"Reads due OutboxMessage"| db
    end

    patient -->|"Taps Book"| app
```

**Request and responses**

```text
POST /appointments
Authorization: Bearer <token>
Idempotency-Key: 6f1c2e4a-1b7d-4c55-9a0e-3d2f8b9c7e10

{ "doctor_id": "dr-x", "slot_start": "2026-12-17T10:20:00+02:00" }

201 Created         { "appointment_id": "a-981", "status": "confirmed" }
409 Slot taken      { "error": "slot_taken", "next_free": ["10:40", "11:00", "11:20"] }
409 Limit reached   { "error": "limit_reached", "max_future": 3 }
422 Key reused      { "error": "idempotency_key_reused" }
```

**Stored data**

| Record | Fields | Rule |
| ------ | ------ | ---- |
| `Appointment` | `id`, `doctor_id`, `slot_start`, `patient_id`, `status` (`confirmed`, `cancelled`), `created_at` | Unique index on (`doctor_id`, `slot_start`) where `status = confirmed` |
| `IdempotencyRecord` | `patient_id`, `key` (key), `doctor_id`, `slot_start`, `response_code`, `response_body`, `created_at` | Deleted after 24 hours |
| `OutboxMessage` | `id`, `appointment_id`, `type` (`confirmation`, `reminder`, `cancellation`), `send_after`, `status` (`pending`, `sent`, `failed`), `attempts` | One `confirmation` per appointment |
| `Patient` | `id`, `name`, `phone` | Row locked during a booking of that Patient |

- **Correctness rule:** the unique index decides who gets the slot. The Booking API does not check for a free slot before the insert; it inserts and maps a unique violation to "Slot taken."
- **Limit rule:** the transaction locks the `Patient` row first (`SELECT ... FOR UPDATE`), then counts the future confirmed appointments. Two parallel bookings of one Patient run one after the other.
- **Access rule:** `patient_id` comes only from the verified token, never from the request body.

### 2.5 Main sequence and recovery

**Normal path and the race for one slot**

```mermaid
sequenceDiagram
    participant P1 as Patient App 1
    participant P2 as Patient App 2
    participant API as Booking API
    participant DB as Booking Database

    P1->>API: POST /appointments Dr. X 10:20, key K1
    P2->>API: POST /appointments Dr. X 10:20, key K2
    API->>DB: Tx 1: lock Patient 1, count = 1, insert Appointment, IdempotencyRecord K1, OutboxMessage
    API->>DB: Tx 2: lock Patient 2, count = 0, insert Appointment
    DB-->>API: Tx 1 committed
    DB-->>API: Tx 2: unique violation on (Dr. X, 10:20)
    API->>DB: Tx 2 rolled back, then save IdempotencyRecord K2 with 409 and next free slots
    API-->>P1: 201 Confirmed
    API-->>P2: 409 Slot taken, next free 10:40, 11:00, 11:20
```

**Success point:** the Booking Database commits Tx 1. From that point the slot is not in any later free-slot list read from the database, and the confirmation SMS is waiting in the outbox. Patient 2 gets an answer in one round trip and can book 10:40 at once.

**Failure and recovery: the response is lost after the commit**

```mermaid
sequenceDiagram
    participant App as Patient App
    participant API as Booking API
    participant DB as Booking Database
    participant Worker as Notification Worker

    App->>API: POST /appointments Dr. X 10:20, key K1
    API->>DB: Insert Appointment a-981, IdempotencyRecord K1 (201), OutboxMessage
    DB-->>API: Committed
    Note over App,API: The mobile network drops, and the App gets no response
    App->>API: Repeat POST /appointments Dr. X 10:20, key K1
    API->>DB: Read IdempotencyRecord (Patient 1, K1)
    DB-->>API: 201, appointment a-981
    API-->>App: 201 Confirmed, appointment a-981
    Worker->>DB: Read due OutboxMessage
    Worker->>Worker: One confirmation SMS for a-981
```

The Patient App keeps the key K1 until it gets an answer, and uses a new key only for a new booking. Without the key, the repeat would get "Slot taken" for the Patient's own slot, and the Patient would think the booking failed. If the Booking API instance stops after the commit and before the answer, the repeat goes to the other instance and gets the same saved response. If the API stops before the commit, the transaction rolls back, no `IdempotencyRecord` exists, and the repeat books the slot as a first request.

### 2.6 Solutions and decision

| Solution | Approach | Benefit | Cost or risk | Requirement fit |
| -------- | -------- | ------- | ------------ | --------------- |
| A. One-step booking with a unique index | The Patient taps "Book"; one transaction inserts the appointment; the unique index rejects the second insert | One store decides. No hold to expire. A lost response is solved by the `IdempotencyRecord` in the same transaction. | A Patient learns that the slot is taken only after the tap; in the burst, 34 of 50 Patients per popular doctor get "Slot taken." | BOOK-1: enforced by the database. BOOK-2: same transaction. BOOK-3: one insert per attempt. |
| B. Hold, then confirm, with a Redis lock | A tap on a slot sets a Redis key (`SET NX`, 5 minutes) for the Patient; the Patient then confirms, and the Booking API writes the appointment | The Patient sees "Held for you" before the confirm. Fewer failed confirms in the burst. | Two stores must agree: the hold can expire during a slow confirm, or Redis can lose a key at a restart, so the database still needs the unique index. Holds block slots for Patients who leave the screen. A new container to run. | BOOK-1: needs the unique index anyway. BOOK-2: needs keys for both steps. Conflicts with "MUST NOT hold a slot for a Patient who did not confirm." |

**Decision: A.** Deciding reason: BOOK-1 needs the unique index in both solutions, and the Patient is already signed in, so the booking has only one step. B adds a second store and a timeout without a stronger guarantee. Negative consequence: in the 08:00 burst, most Patients of a popular doctor get "Slot taken" after the tap. The answer includes the next 3 free slots to make the next tap fast.

### 2.7 Implementation, risks, and open questions

1. Add the partial unique index on `Appointment` (`doctor_id`, `slot_start`) where `status = confirmed`.
2. Add `IdempotencyRecord` and a daily job that deletes records older than 24 hours.
3. In the Patient App, create the key at the first tap and keep it until a response arrives.
4. Add the daily BOOK-1 query and an alert if it returns a row.

Checks before release:

- Send 50 parallel bookings for 16 slots of one doctor. Verify 16 confirmed appointments, 34 "Slot taken," and 16 outbox messages.
- Send the same request with the same key 3 times. Verify one appointment, one outbox message, and 3 equal responses.
- Send two bookings of one Patient with 2 future appointments at the same time. Verify one 201 and one "Limit reached."
- Stop a Booking API instance after the commit. Verify that the repeat gets 201 from the other instance.

| Risk | Effect | Response | Owner |
| ---- | ------ | -------- | ----- |
| Lock waits on the `Patient` row or the index in the burst exceed BOOK-3 | Slow answers at 08:00 | Load test at 16.67 bookings/s before release; open the slots of popular doctors at different minutes if the test fails | Backend engineer |
| A Patient App version does not keep the key between repeats | Patients see "Slot taken" for their own slot | Test the repeat in each App release; the App shows own appointments after a "Slot taken" answer | Mobile engineer |

| Open question | Next action | Owner | Answer needed |
| ------------- | ----------- | ----- | ------------- |
| Do clinics accept that 34 of 50 Patients per popular doctor get "Slot taken" at 08:00, or do they want a waiting list? | Show the burst numbers to 3 clinics | Product owner | Before Solution A is accepted; a waiting list changes the feature bounds |
