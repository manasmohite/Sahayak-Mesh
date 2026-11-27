# Sahayak Mesh — Stage 3 Risk Spikes Protocol & Runbook

> **Purpose:** Validate the two highest-risk technical assumptions on physical Android hardware before building full application features.  
> **Source of Truth:** `docs/bible.md` (§7 Phase 1 & §9 Evaluation Plan).

---

## 1. Overview of Stage 3 Spikes

| Spike | Layer | Core Question | Target Performance Budget | Owner |
|---|---|---|---|---|
| **Spike S1** | Edge AI | Can Gemma 2B (int4) run on the *weakest* phone within memory and latency budgets? | Time-to-JSON ≤ 8s (p50) / 15s (p95), RAM ≤ 2.5 GB | Krisha |
| **Spike S2** | Mesh Transport | Do 3 phones discover, connect, and exchange bytes reliably over Nearby Connections without Wi-Fi AP? | Delivery across 2 hops (A → B → C) ≤ 30s | Manas |

---

## 2. Spike S1: On-Device LLM Inference (MediaPipe Gemma 2B)

### 2.1 The Goal
Prove that a small language model on an Android phone (offline, in airplane mode) can extract raw volunteer speech/text into a validated JSON report adhering to `shared/schemas/report.schema.json`.

### 2.2 Sideloading the Model File
Because the model weights (~1.3 GB – 1.8 GB) cannot be downloaded during an off-grid disaster, they are pre-bundled or sideloaded prior to deployment:

1. Obtain `gemma-2b-it-cpu-int4.bin` (or `gemma-2b-it-gpu-int4.bin`) from Google MediaPipe GenAI Kaggle repository:
   - Kaggle: `google/gemma/tfLite/gemma-2b-it-cpu-int4`
2. Connect the phone via USB with USB Debugging enabled.
3. Push the model to the device's local tmp directory:
   ```powershell
   adb push gemma-2b-it-cpu-int4.bin /data/local/tmp/
   ```
   *Alternative:* Copy the file to the phone's `Download/` folder via Windows File Explorer (`/sdcard/Download/gemma-2b-it-cpu-int4.bin`).

### 2.3 Step-by-Step Test Procedure
1. Install and launch the **Sahayak Mesh** app on the weakest test phone.
2. Select the **Gemma LLM (Spike S1)** tab.
3. Verify the file path matches `/data/local/tmp/gemma-2b-it-cpu-int4.bin`.
4. Tap **Load MediaPipe Model**.
   - Note the **Cold Load Duration** (ms) and **Peak RAM** (MB).
5. Select the **Demo S2 (Truck)** preset prompt:
   > *"Shelter two needs a truck, a hundred and twenty people stranded, road flooded, it's urgent."*
6. Tap **Run Extraction & Validate**.
7. Observe:
   - **Time-to-JSON** (total elapsed ms).
   - **Tokens generated per second**.
   - **Validation Gate Result**: Confirm it outputs `VALIDATION GATE: PASSED` with resource `TRUCK`, quantity `1`, urgency `4`, and people `120`.

### 2.4 Go / No-Go Decision Gate (Bible §7)
- **GO:** Time-to-JSON ≤ 15s (p95), peak RAM ≤ 2.5 GB, exact match on `TRUCK` and `urgency ≥ 4`.
- **NO-GO Fallback:** If Gemma 2B OOM-kills the weakest device or exceeds 20s latency:
  1. Switch to **Qwen2.5-1.5B** via llama.cpp.
  2. If still exceeding budget, activate the **Rule-Based Regex/Keyword Extractor** as primary and use LLM for clarification only (non-negotiable safety chain built into `ExtractionValidator.kt`).

---

## 3. Spike S2: Nearby Connections P2P Mesh (A ↔ B ↔ C)

### 3.1 The Goal
Prove that 3 physical Android phones can discover each other, form a peer-to-peer cluster using low-power BLE/Bluetooth, maintain connectivity via a foreground service, and relay a packet across 2 hops (Phone A → Phone B → Phone C).

### 3.2 Hardware Role Assignment

| Device | Role | Radio Identity | Physical Location | Function |
|---|---|---|---|---|
| **Phone A** | S2 Volunteer | `PHONE_A` | Room 1 | Generates report packet (`hop=0`) |
| **Phone B** | Relay Node | `PHONE_B` | Hallway / Room 2 | In range of A and C; forwards packet (`hop=1`) |
| **Phone C** | HQ Gateway | `PHONE_C` | Room 3 | Connected to Laptop via USB; receives packet (`hop=2`) |

### 3.3 Forcing the Multi-Hop (Avoiding Direct A → C)
To prove store-and-forward mesh routing in the demo:
1. **Physical distance:** Keep Phone A and Phone C separated so their radios cannot bridge directly.
2. **Software Allowlist Test Harness:**
   - `PHONE_A` allowlist: `[PHONE_B]`
   - `PHONE_B` allowlist: `[PHONE_A, PHONE_C]` (Relay mode enabled)
   - `PHONE_C` allowlist: `[PHONE_B]`
   Toggle the **Force Multi-Hop** switch in the app to enforce this rule during testing.

### 3.4 Step-by-Step Test Procedure
1. On all 3 phones, disable Wi-Fi and Cellular Mobile Data (Airplane Mode with Bluetooth ON).
2. Install the app on all 3 phones.
3. Open the app on each phone and select the **Nearby Mesh (Spike S2)** tab.
4. Set role chips:
   - Device 1: Tap **Phone A (Volunteer)**.
   - Device 2: Tap **Phone B (Relay)**.
   - Device 3: Tap **Phone C (HQ Gateway)**.
5. Tap **Start Mesh** on all three devices.
6. Observe the log stream:
   - Devices advertise and discover each other under service `com.sp19.sahayakmesh`.
   - `PHONE_A` connects to `PHONE_B`.
   - `PHONE_B` connects to `PHONE_C`.
   - Connected peers count shows `1` on A, `2` on B, and `1` on C.
7. On **Phone A**, tap **Send Packet to Connected Peers**:
   - Phone A logs: `Sent packet <msg_id> to 1 peer(s) (hop=0)`.
   - Phone B logs: `★ Packet <msg_id> received! Hops=1 -> Forwarded to PHONE_C`.
   - Phone C logs: `★ Packet <msg_id> received! Hops=2`.
8. Lock the screen on Phone B and walk around: verify the persistent notification keeps `MeshForegroundService` alive without OS battery-killer termination.

### 3.5 Go / No-Go Decision Gate (Bible §7)
- **GO:** Packet traverses A → B → C with hop counter = 2 in ≤ 30s, and duplicate transmissions are dropped.
- **NO-GO Fallback:** If BLE advertising fails or discovery stalls:
  1. Toggle Bluetooth off/on.
  2. Confirm `ConnectionOptions` uses `Strategy.P2P_CLUSTER`.
  3. Verify battery optimization is set to "Unrestricted" in Android app settings.

---

## 4. How to Build & Install from Android Studio

1. Open Android Studio (Hedgehog 2023.1.1+ / Iguana / Jellyfish).
2. Select **Open** and choose `d:\GitHub\Sahayak-Mesh\android`.
3. Allow Gradle to sync dependencies (`play-services-nearby`, `tasks-genai`, Compose).
4. Connect test phone via USB:
   ```powershell
   adb devices
   ```
5. Click **Run 'app'** (`Shift + F10`) or install via command line:
   ```powershell
   cd android
   .\gradlew assembleDebug
   adb install app/build/outputs/apk/debug/app-debug.apk
   ```
