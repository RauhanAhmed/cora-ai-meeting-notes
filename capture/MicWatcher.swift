import Foundation
import CoreAudio

// Prints "MIC_ON" / "MIC_OFF" to stdout whenever *any* process starts or stops
// using the system's default input device. This mirrors how background apps
// (Micro Snitch, OverSight, and reportedly Notion's desktop app) detect a
// meeting starting: CoreAudio's kAudioDevicePropertyDeviceIsRunningSomewhere
// is a public HAL property that reports mic-in-use state without needing to
// know which process opened it, and without any extra permission prompt
// beyond what recording already requires. Event-driven via a property
// listener block, not polled, so it reacts immediately.

var currentDeviceID: AudioDeviceID = kAudioObjectUnknown
var lastState: Bool?
var runningListenerBlock: AudioObjectPropertyListenerBlock?

func defaultInputDevice() -> AudioDeviceID {
    var deviceID = AudioDeviceID(0)
    var size = UInt32(MemoryLayout<AudioDeviceID>.size)
    var address = AudioObjectPropertyAddress(
        mSelector: kAudioHardwarePropertyDefaultInputDevice,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
    AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &deviceID)
    return deviceID
}

func isRunningSomewhere(_ deviceID: AudioDeviceID) -> Bool {
    var running: UInt32 = 0
    var size = UInt32(MemoryLayout<UInt32>.size)
    var address = AudioObjectPropertyAddress(
        mSelector: kAudioDevicePropertyDeviceIsRunningSomewhere,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
    let status = AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &running)
    return status == noErr && running != 0
}

func emit(_ running: Bool) {
    if lastState == running { return }
    lastState = running
    print(running ? "MIC_ON" : "MIC_OFF")
    fflush(stdout)
}

// ---- which apps use the microphone (macOS 14.2 and later) -------------------------------
// "MIC_APPS <bundle id>,<bundle id>" at start and on every change, an empty list included. It names the
// call app at once, whatever its windows show and whichever microphone it uses. Reads flags only: no
// audio is opened. Helpers without a bundle id (Cora's own recorder) are left out.
@available(macOS 14.2, *)
final class MicApps {
    private var watched: Set<AudioObjectID> = []
    private var last: [String: String] = [:]
    private var pending = false
    private var settle = 0

    private static func address(_ selector: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }
    private func processes() -> [AudioObjectID] {
        var address = Self.address(kAudioHardwarePropertyProcessObjectList), size: UInt32 = 0
        let system = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr, size > 0 else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &ids) == noErr else { return [] }
        return Array(ids.prefix(Int(size) / MemoryLayout<AudioObjectID>.size))
    }
    private func runs(_ selector: AudioObjectPropertySelector, _ id: AudioObjectID) -> Bool {
        var address = Self.address(selector), on: UInt32 = 0, size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(id, &address, 0, nil, &size, &on) == noErr && on != 0
    }
    private func bundle(_ id: AudioObjectID) -> String {
        var address = Self.address(kAudioProcessPropertyBundleID), size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        var name: Unmanaged<CFString>?
        guard AudioObjectGetPropertyData(id, &address, 0, nil, &size, &name) == noErr else { return "" }
        return (name?.takeRetainedValue() as String?) ?? ""
    }
    private func soon() {   // one app starting sets off several changes
        if pending { return }
        pending = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { self.pending = false; self.refresh() }
        settle += 1
        let mine = settle   // an app that has only just appeared may start in between, unannounced
        for delay in [0.4, 1.5] { DispatchQueue.main.asyncAfter(deadline: .now() + delay) { if mine == self.settle { self.refresh() } } }
    }
    private func refresh() {
        let ids = processes()
        for id in ids where !watched.contains(id) {
            // macOS never announces IsRunningInput and IsRunningOutput themselves (seen on macOS 26):
            // these change with them, and are announced.
            for (selector, scope) in [(kAudioProcessPropertyIsRunning, kAudioObjectPropertyScopeGlobal),
                                      (kAudioProcessPropertyDevices, kAudioObjectPropertyScopeInput),
                                      (kAudioProcessPropertyDevices, kAudioObjectPropertyScopeOutput)] {
                var address = Self.address(selector, scope)
                AudioObjectAddPropertyListenerBlock(id, &address, DispatchQueue.main) { [weak self] _, _ in self?.soon() }
            }
        }
        watched = Set(ids)   // a listener ends with its process
        for (name, selector) in [("MIC_APPS", kAudioProcessPropertyIsRunningInput), ("SOUND_APPS", kAudioProcessPropertyIsRunningOutput)] {
            let apps = ids.filter { runs(selector, $0) }.map(bundle)
            let line = Set(apps).filter { !$0.isEmpty && !$0.contains(",") }.sorted().joined(separator: ",")
            if line == last[name] { continue }
            last[name] = line
            print("\(name) \(line)")
        }
        fflush(stdout)
    }
    func start() {
        var address = Self.address(kAudioHardwarePropertyProcessObjectList)
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, DispatchQueue.main) { [weak self] _, _ in self?.soon() }
        refresh()
    }
}

func runningPropertyAddress() -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(
        mSelector: kAudioDevicePropertyDeviceIsRunningSomewhere,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
}

func subscribe(to deviceID: AudioDeviceID, switched: Bool = false) {
    guard deviceID != kAudioObjectUnknown else { return }
    currentDeviceID = deviceID
    var address = runningPropertyAddress()
    let block: AudioObjectPropertyListenerBlock = { _, _ in
        emit(isRunningSomewhere(currentDeviceID))
    }
    runningListenerBlock = block
    AudioObjectAddPropertyListenerBlock(deviceID, &address, DispatchQueue.main, block)
    // Just switched to (a headset connecting): the call needs a moment to move over, and an "off" now
    // would end a recording that goes on.
    let running = isRunningSomewhere(deviceID)
    if switched && !running && lastState == true {
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { emit(isRunningSomewhere(currentDeviceID)) }
    } else {
        emit(running)
    }
}

func unsubscribeCurrent() {
    guard currentDeviceID != kAudioObjectUnknown, let block = runningListenerBlock else { return }
    var address = runningPropertyAddress()
    AudioObjectRemovePropertyListenerBlock(currentDeviceID, &address, DispatchQueue.main, block)
    runningListenerBlock = nil
}

var micApps: AnyObject?
if #available(macOS 14.2, *) {
    let apps = MicApps()
    apps.start()
    micApps = apps
}
subscribe(to: defaultInputDevice())

// The default input device can change (e.g. switching to a headset or
// external mic) mid-run; re-subscribe to whichever device is now default.
var defaultDeviceAddress = AudioObjectPropertyAddress(
    mSelector: kAudioHardwarePropertyDefaultInputDevice,
    mScope: kAudioObjectPropertyScopeGlobal,
    mElement: kAudioObjectPropertyElementMain)
let defaultDeviceListenerBlock: AudioObjectPropertyListenerBlock = { _, _ in
    let newDevice = defaultInputDevice()
    if newDevice != currentDeviceID {
        unsubscribeCurrent()
        subscribe(to: newDevice, switched: true)
    }
}
AudioObjectAddPropertyListenerBlock(
    AudioObjectID(kAudioObjectSystemObject), &defaultDeviceAddress, DispatchQueue.main, defaultDeviceListenerBlock)

print("Mic watcher started.")
fflush(stdout)
// If Cora itself is gone (a crash), finish as after a normal stop: never go on with no app on screen.
// src/main.js sets CORA_APP_PID; a helper started by hand has none and runs on.
let coraPID = ProcessInfo.processInfo.environment["CORA_APP_PID"].flatMap { Int32($0) }
let coraEnded = coraPID.map { DispatchSource.makeProcessSource(identifier: $0, eventMask: .exit, queue: .main) }
coraEnded?.setEventHandler { exit(0) }
coraEnded?.resume()
if let coraPID, kill(coraPID, 0) != 0 { exit(0) }   // gone before the watch began

RunLoop.main.run()
