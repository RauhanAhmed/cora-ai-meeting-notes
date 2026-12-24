import Foundation
import Cocoa
import ApplicationServices
import CoreAudio

// Cora Native Accessibility Speaker Watcher
// Monitors active meeting applications (Google Meet in Chrome/Brave/Edge/Safari, Zoom, Teams, Slack)
// via macOS Accessibility APIs (AXUIElement) to track who is speaking in real time with exact names.

struct SpeakerEvent: Codable, Equatable {
    let start_sec: Double
    var end_sec: Double
    let speaker_name: String
    let source_app: String
    var is_self: Bool = false
}

// Who is marked as speaking, scan by scan, as turns. People can overlap, and a
// turn ends when its mark goes away: a silent call must not keep crediting
// whoever spoke last. Pure (times are passed in), so --self-test covers it.
struct SpeakerTracker {
    static let scanInterval = 0.5
    // Apps blink the mark off between words; a gap up to this long is one turn.
    static let hangover = 1.5
    private struct Turn { let start: Double; var lastSeen: Double; let app: String; let isSelf: Bool }
    private var open: [String: Turn] = [:]
    private(set) var events: [SpeakerEvent] = []

    /// Records one scan; returns the names that just started speaking.
    mutating func update(_ speaking: [String: Bool], app: String, at now: Double) -> [String] {
        closeTurns(at: now, all: false)
        var started: [String] = []
        for (name, isSelf) in speaking {
            if open[name] != nil { open[name]!.lastSeen = now } else {
                open[name] = Turn(start: now, lastSeen: now, app: app, isSelf: isSelf)
                started.append(name)
            }
        }
        return started.sorted()
    }

    mutating func finish(at now: Double) { closeTurns(at: now, all: true) }

    private mutating func closeTurns(at now: Double, all: Bool) {
        for (name, turn) in open where all || now - turn.lastSeen > Self.hangover {
            events.append(SpeakerEvent(start_sec: turn.start, end_sec: min(now, turn.lastSeen + Self.scanInterval),
                                       speaker_name: name, source_app: turn.app, is_self: turn.isSelf))
            open[name] = nil
        }
        events.sort { ($0.start_sec, $0.speaker_name) < ($1.start_sec, $1.speaker_name) }
    }
}

var tracker = SpeakerTracker()

/// When to ask an app to expose its accessibility tree. Electron and Chromium
/// switch it on only once 2 s pass without another request, so asking on every
/// scan kept Slack's tree empty for a whole call. Ask once per process, and
/// again after `retryAfter` only while its windows still look empty.
struct TreeWaker {
    static let retryAfter = 10.0
    static let emptyTreeNodes = 30
    private var askedAt: [pid_t: Double] = [:]
    private var awake: Set<pid_t> = []

    mutating func shouldAsk(_ pid: pid_t, at now: Double) -> Bool {
        if let asked = askedAt[pid], awake.contains(pid) || now - asked < Self.retryAfter { return false }
        askedAt[pid] = now
        return true
    }

    mutating func saw(_ pid: pid_t, largestTree nodes: Int) {
        if nodes > Self.emptyTreeNodes { awake.insert(pid) } else { awake.remove(pid) }
    }
}
var treeWaker = TreeWaker()
var outputFile: URL? = nil
let launchTime = ProcessInfo.processInfo.systemUptime   // like the audio, it stands still while the Mac sleeps
// When the audio file's 0:00 happened. The capture helper opens the mic after
// this process starts; Electron relays that moment on stdin ("ANCHOR <epoch>").
var audioAnchor: Double? = nil   // on this process's clock
// Apps light the mark a little after the voice starts.
let indicatorLag = 0.4

func elapsedSeconds() -> Double {
    return ProcessInfo.processInfo.systemUptime - launchTime
}

/// A turn on this process's clock, moved onto the audio file's.
func onAudioClock(_ event: SpeakerEvent, offset: Double) -> SpeakerEvent? {
    let start = max(0, event.start_sec - offset), end = event.end_sec - offset
    guard end - start >= 0.3 else { return nil }
    return SpeakerEvent(start_sec: start, end_sec: end, speaker_name: event.speaker_name,
                        source_app: event.source_app, is_self: event.is_self)
}

func formatTimestamp(_ seconds: Double) -> String {
    let s = Int(seconds)
    let m = s / 60
    let sec = s % 60
    return String(format: "%02d:%02d", m, sec)
}

func updateSpeakers(_ speaking: [String: Bool], from app: String, at now: Double) {
    for name in tracker.update(speaking, app: app, at: now) {
        print("[\(formatTimestamp(now))] SPEAKER_ACTIVE: \(name) (\(app))")
    }
    fflush(stdout)
}

func saveTimeline() {
    tracker.finish(at: elapsedSeconds())
    let offset = (audioAnchor ?? 0) + indicatorLag
    if audioAnchor == nil { print("No audio start received; turns stay on this process's clock") }
    guard let outURL = outputFile else { return }

    struct FormattedTurn: Codable {
        let start: String
        let end: String
        let start_sec: Double
        let end_sec: Double
        let speaker_name: String
        let source_app: String
        let is_self: Bool
    }

    let formatted = tracker.events.compactMap { onAudioClock($0, offset: offset) }.map {
        FormattedTurn(
            start: formatTimestamp($0.start_sec),
            end: formatTimestamp($0.end_sec),
            start_sec: round($0.start_sec * 10) / 10,
            end_sec: round($0.end_sec * 10) / 10,
            speaker_name: $0.speaker_name,
            source_app: $0.source_app,
            is_self: $0.is_self
        )
    }

    if let data = try? JSONEncoder().encode(formatted) {
        try? data.write(to: outURL)
        print("Saved speaker timeline (\(formatted.count) turns) to \(outURL.path)")
    }
}

// Graceful stop, on the main queue: a raw signal handler could interrupt a scan
// halfway through changing the turns it is about to save.
let stopSignals = [SIGINT, SIGTERM].map { number -> DispatchSourceSignal in
    signal(number, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
    source.setEventHandler {
        saveParticipantsIfChanged()
        saveTimeline()
        exit(0)
    }
    source.resume()
    return source
}

func findSpeakingInText(_ text: String) -> String? {
    let patterns = [
        #"^(.+?),.*\bactive speaker\b"#,
        #"^(.+?)\s+is speaking[.!]?$"#,
        #"^(.+?)\s*\((?:is\s+)?speaking\)$"#,
        #"^speaking:\s*(.+)$"#,
    ]
    for pattern in patterns {
        if let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]),
           let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
           let range = Range(match.range(at: 1), in: text) {
            let name = String(text[range]).trimmingCharacters(in: .whitespacesAndNewlines)
            if isValidPersonName(name) { return name }
        }
    }
    return nil
}

// Each person's video-tile AXTabGroup exposes a description like "Kihu,
// Computer audio unmuted, Video off" — and, per findSpeakingInText() above,
// gains an ", active speaker" suffix while they're actually talking (this
// took setting AXEnhancedUserInterface and catching a live speaker turn in
// a DEBUG=1 dump to find — an earlier belief that Zoom exposed no speaking
// state at all was wrong, just untested against the right moment). This
// roster still matters on its own even now that live speaking state works:
// it's the fallback the Python side uses to name the mic-vs-system-audio
// "You/Participant" split's "not you" bucket on a 2-person call whenever
// the active-speaker text doesn't fire (e.g. this permission/flag not yet
// in effect, or a moment AX just misses).
func isValidPersonName(_ text: String) -> Bool {
    var trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    while trimmed.hasPrefix("!") || trimmed.hasPrefix("*") || trimmed.hasPrefix("#") || trimmed.hasPrefix("@") || trimmed.hasPrefix("-") || trimmed.hasPrefix("•") {
        trimmed = String(trimmed.dropFirst()).trimmingCharacters(in: .whitespacesAndNewlines)
    }
    if trimmed.count < 3 || trimmed.count > 35 { return false }
    if trimmed.contains(":") || trimmed.contains("/") || trimmed.contains("@") || trimmed.contains(",") || trimmed.contains("–") || trimmed.contains("_") || trimmed.contains("#") || trimmed.contains("$") || trimmed.contains("%") { return false }
    if trimmed.rangeOfCharacter(from: .decimalDigits) != nil { return false }
    
    let lower = trimmed.lowercased()
    if ["participant", "unknown", "someone", "nobody", "you", "everyone"].contains(lower) { return false }
    // A tile's own status text, read where the name was expected.
    if ["presenting", "is presenting", "pinned", "spotlighted", "muted", "unmuted", "host", "co-host", "guest", "hand raised",
        "raised hand", "on hold", "in lobby", "connecting", "reconnecting", "reactions", "profile"].contains(lower) { return false }
    let uiWords = Set(["video", "audio", "settings", "microphone", "camera", "mute", "unmute", "share", "recording"])
    let words = Set(lower.components(separatedBy: CharacterSet.letters.inverted).filter { !$0.isEmpty })
    if !words.isDisjoint(with: uiWords) { return false }
    let badTokens = [
        "notetaker", "note taker", "meeting notes", "tldv", "read.ai", "otter.ai", "otter", "fireflies",
        "fathom", "granola", "fellow", "airgram", "tactiq", "avoma", "supernormal", "bluedot", "meetgeek",
        "cogram", "circleback", "clibri", "krisp", "vowel", "grain", "transcriber", "recorder", "bot",
        "presentation", "google calendar", "slack", "zoom", "activity", "search", "new message",
        "deployments", "loudspeaker", "keep_outline", "frame_person", "test_speakers", "draw", "keep", "channel"
    ]
    for bad in badTokens {
        // One-word entries match whole words only: "bot" must not reject "Abbott".
        if bad.allSatisfy({ $0.isLetter }) ? words.contains(bad) : lower.contains(bad) { return false }
    }
    return true
}

func extractParticipantName(_ text: String) -> String? {
    if text.contains(",") && (text.contains("audio") || text.contains("Video") || text.contains("speaker")) {
        let parts = text.split(separator: ",")
        if let first = parts.first {
            let name = String(first).trimmingCharacters(in: .whitespacesAndNewlines)
            if isValidPersonName(name) {
                return name
            }
        }
    }
    // Zoom: "View Jane's profile"
    if text.hasPrefix("View ") && text.hasSuffix("'s profile") {
        let raw = text.dropFirst(5).dropLast(10)
        let name = String(raw).trimmingCharacters(in: .whitespacesAndNewlines)
        if isValidPersonName(name) {
            return name
        }
    }
    if let regex = try? NSRegularExpression(pattern: #"^View (.+?)(?:['’]s)? profile$"#, options: [.caseInsensitive]),
       let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
       let range = Range(match.range(at: 1), in: text) {
        let name = String(text[range])
        if isValidPersonName(name) { return name }
    }
    // Google Meet: "More options for Jane Doe"
    if text.hasPrefix("More options for ") {
        let name = String(text.dropFirst("More options for ".count)).trimmingCharacters(in: .whitespacesAndNewlines)
        if isValidPersonName(name) {
            return name
        }
    }
    return nil
}

// ---- participant tiles ------------------------------------------------------
// Every supported call app marks who is speaking inside that person's tile. The
// web-based ones (Slack, Teams, and anything in a browser) do it with a CSS
// class, which macOS Accessibility exposes as AXDOMClassList; Zoom desktop does
// it in the tile's label. TileNode is a plain copy of the AX tree so the rules
// run on fixtures (`--parse-tree`) without a call. App-specific strings live in
// TileRules only: when an app changes its markup, that is the edit.
struct TileNode: Codable {
    var role: String = ""
    var label: String = ""     // description, else title
    var value: String = ""
    var classes: [String] = []
    var domId: String = ""
    var children: [TileNode] = []
    var element: AXUIElement? = nil   // where it was read from; not part of a saved tree

    enum CodingKeys: String, CodingKey { case role, label, value, classes, domId, children }
    init() {}
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        role = try c.decodeIfPresent(String.self, forKey: .role) ?? ""
        label = try c.decodeIfPresent(String.self, forKey: .label) ?? ""
        value = try c.decodeIfPresent(String.self, forKey: .value) ?? ""
        classes = try c.decodeIfPresent([String].self, forKey: .classes) ?? []
        domId = try c.decodeIfPresent(String.self, forKey: .domId) ?? ""
        children = try c.decodeIfPresent([TileNode].self, forKey: .children) ?? []
    }

    func first<T>(_ pick: (TileNode) -> T?) -> T? {
        if let hit = pick(self) { return hit }
        for child in children { if let hit = child.first(pick) { return hit } }
        return nil
    }
    func hasClass(_ wanted: Set<String>) -> Bool {
        first { $0.classes.contains(where: wanted.contains) ? true : nil } ?? false
    }
}

struct TileReading: Equatable {
    var people: [String: Bool] = [:]    // name -> is the user
    var speaking: Set<String> = []
    var selfSpeaking = false            // marked, though the app names no one ("You are speaking")
    mutating func add(_ name: String, isSelf: Bool, speaking marked: Bool) {
        people[name] = (people[name] ?? false) || isSelf
        if marked { speaking.insert(name) }
    }
}

enum TileRules {
    static let slackTile = "p-huddle_peer_tile"
    static let slackSpeaking: Set<String> = ["p-huddle_peer_tile__overlay--active_speaker"]
    static let slackOwnTileId = "huddle-grid-gridcell-self_"
    // Meet's class names are generated and change between releases.
    static let meetTile = "oZRSLe"
    static let meetSpeaking: Set<String> = ["kssMZb", "BlxGDf"]
    static let teamsSpeaking: Set<String> = ["vdi-frame-occlusion"]
    static let zoomWebFrame = "__video-frame"
    static let zoomWebFrameActive = "__video-frame--active"
    static let zoomWebName = "video-avatar__avatar-footer"
}

/// "Asha Verma (Host, me)" -> ("Asha Verma", true). nil when it is not a name.
func tilePerson(_ raw: String) -> (name: String, isSelf: Bool)? {
    var text = raw.components(separatedBy: .newlines).first ?? ""
    var isSelf = false
    while let open = text.range(of: #"\s*\([^()]*\)\s*$"#, options: .regularExpression) {
        let note = text[open].lowercased()
        if note.range(of: #"\b(me|you)\b"#, options: .regularExpression) != nil { isSelf = true }
        text.removeSubrange(open)
    }
    text = text.trimmingCharacters(in: .whitespacesAndNewlines)
    // Slack: "Asha Verma's profile" or "View Asha Verma's profile".
    if text.hasSuffix(" profile") {
        text = String(text.dropLast(8))
        if text.hasPrefix("View ") { text = String(text.dropFirst(5)) }
        for possessive in ["'s", "’s"] where text.hasSuffix(possessive) { text = String(text.dropLast(2)) }
    }
    if text.lowercased() == "you" { return ("You", true) }
    return isValidPersonName(text) ? (text, isSelf) : nil
}

/// What labels outside a recognised tile may say. A chat app's window is full of
/// people who are not on the call ("View Asha's profile" beside each message).
enum LabelTrust: String { case none, speaking, all }

func labelTrust(app: String, title: String) -> LabelTrust {
    let t = title.lowercased()
    if app == "Slack" || t.contains("slack") { return t.contains("huddle") ? .all : .none }
    return app == "Microsoft Teams" ? .speaking : .all
}

func readTiles(_ root: TileNode, labels: LabelTrust) -> TileReading {
    var out = TileReading()
    readTiles(root, labels: labels, into: &out)
    return out
}

private func readTiles(_ node: TileNode, labels: LabelTrust, into out: inout TileReading) {
    // Slack huddle, desktop or browser.
    if node.classes.contains(TileRules.slackTile) {
        let named = node.first { n in n.label.hasSuffix(" profile") ? tilePerson(n.label) : nil }
        if let person = named {
            out.add(person.name, isSelf: person.isSelf || node.domId.hasPrefix(TileRules.slackOwnTileId),
                    speaking: node.hasClass(TileRules.slackSpeaking))
        }
        return
    }
    // Google Meet.
    if node.classes.contains(TileRules.meetTile) {
        let options = "More options for "
        let named = node.first { n in n.label.hasPrefix(options) ? tilePerson(String(n.label.dropFirst(options.count))) : nil }
            ?? node.first { n in n.role == "AXStaticText" ? tilePerson(n.value.isEmpty ? n.label : n.value) : nil }
        if let person = named {
            out.add(person.name, isSelf: person.isSelf, speaking: node.hasClass(TileRules.meetSpeaking))
        }
        return
    }
    // Teams, desktop (a web view) or browser: "Asha Verma, Unverified, muted, Context menu is available".
    if node.role == "AXMenuItem", node.label.contains(","),
       node.label.range(of: #"\b(un)?muted\b|\bvideo is\b"#, options: [.regularExpression, .caseInsensitive]) != nil {
        let first = String(node.label.split(separator: ",")[0]).replacingOccurrences(of: " Unverified", with: "")
        if let person = tilePerson(first) {
            let isSelf = person.isSelf || node.label.range(of: "myself video", options: .caseInsensitive) != nil
            out.add(person.name, isSelf: isSelf, speaking: node.hasClass(TileRules.teamsSpeaking))
        }
        return
    }
    // Zoom web client.
    if node.classes.contains(where: { $0.hasSuffix(TileRules.zoomWebFrame) || $0.hasSuffix(TileRules.zoomWebFrameActive) }) {
        let footer = node.first { n in n.classes.contains(TileRules.zoomWebName) ? n : nil }
        let named = footer?.first { n in tilePerson(n.value.isEmpty ? n.label : n.value) }
        if let person = named {
            out.add(person.name, isSelf: person.isSelf,
                    speaking: node.classes.contains { $0.hasSuffix(TileRules.zoomWebFrameActive) })
        }
        return
    }
    // Labels: Zoom desktop's tiles, Teams' compact window, Webex, older layouts.
    // Labels only, never text content: a message can say "Asha is speaking" too.
    if labels != .none, !node.label.isEmpty {
        if node.label.lowercased().hasPrefix("you are speaking") {
            out.selfSpeaking = true
        } else if let name = findSpeakingInText(node.label), let person = tilePerson(name) {
            out.add(person.name, isSelf: person.isSelf, speaking: true)
        } else if labels == .all, let name = extractParticipantName(node.label), let person = tilePerson(name) {
            out.add(person.name, isSelf: person.isSelf, speaking: false)
        }
    }
    for child in node.children { readTiles(child, labels: labels, into: &out) }
}

/// Copies an AX tree, giving up at the deadline or the node cap: a slow window
/// costs this scan its answer, never the watcher.
struct TreeCopier {
    static let attributes = [kAXRoleAttribute, kAXDescriptionAttribute, kAXTitleAttribute, kAXValueAttribute,
                             "AXDOMClassList", "AXDOMIdentifier", kAXChildrenAttribute] as [String]
    let deadline: Date
    var nodesLeft = 8000
    var truncated = false

    mutating func copy(_ element: AXUIElement, depth: Int = 0) -> TileNode {
        var node = TileNode()
        guard depth <= 60, nodesLeft > 0, Date() < deadline else { truncated = true; return node }
        nodesLeft -= 1
        node.element = element
        var ref: CFArray?
        guard AXUIElementCopyMultipleAttributeValues(element, Self.attributes as CFArray, AXCopyMultipleAttributeOptions(), &ref) == .success,
              let v = ref as? [AnyObject], v.count == Self.attributes.count else { return node }
        node.role = v[0] as? String ?? ""
        let description = v[1] as? String ?? ""
        node.label = description.isEmpty ? (v[2] as? String ?? "") : description
        node.value = v[3] as? String ?? ""
        node.classes = v[4] as? [String] ?? []
        node.domId = v[5] as? String ?? ""
        for child in v[6] as? [AXUIElement] ?? [] { node.children.append(copy(child, depth: depth + 1)) }
        return node
    }
}

/// The smallest part of a window that says all the window says about people. When a busy
/// Mac answers slowly, reading only this keeps the names coming. Nil for one person: their tile
/// alone would hide whoever joins. Two copies of the people stay together: one may be stale.
func tilesPart(_ tree: TileNode, labels: LabelTrust) -> TileNode? {
    let all = readTiles(tree, labels: labels)
    guard all.people.count > 1 else { return nil }
    var part = tree
    while true {
        let holding = part.children.filter { !readTiles($0, labels: labels).people.isEmpty }
        guard holding.count == 1, readTiles(holding[0], labels: labels) == all else { return part }
        part = holding[0]
    }
}

/// Which app holds the call, so the others are left alone while it goes on, and which part of
/// its window shows the people.
struct CallPlace {
    static let keep = 10.0, slowWalk = 0.5, wholeWindowEvery = 2.0
    var pid: pid_t? = nil
    var seenAt = -999.0
    var part: AXUIElement? = nil
    var wholeAt = -999.0
    var labels = LabelTrust.all

    func isCall(_ candidate: pid_t, at now: Double) -> Bool { pid == candidate && now - seenAt < Self.keep }
    /// Only speech makes an app the call: a page that merely lists names must not hide the real one.
    mutating func saw(_ app: pid_t, _ tiles: TileReading, at now: Double) {
        guard !tiles.speaking.isEmpty || tiles.selfSpeaking else { return }
        if pid != app { part = nil; wholeAt = -999 }
        (pid, seenAt) = (app, now)
    }
    /// The call's app shows no one any more: look at every app again at once.
    mutating func lost(_ app: pid_t) { if pid == app { self = CallPlace() } }
    /// Only the people's part of the window, while reading all of it takes too long.
    func partToRead(_ candidate: pid_t, at now: Double) -> AXUIElement? {
        isCall(candidate, at: now) && now - wholeAt < Self.wholeWindowEvery ? part : nil
    }
}
var callPlace = CallPlace()

var knownParticipants: Set<String> = []
var participantsFile: URL? = nil

func participantsFileURL(from speakersFile: URL) -> URL {
    let path = speakersFile.path
    if path.hasSuffix("_speakers.json") {
        let base = String(path.dropLast("_speakers.json".count))
        return URL(fileURLWithPath: base + "_participants.json")
    }
    return speakersFile.deletingLastPathComponent().appendingPathComponent("participants.json")
}

func saveParticipantsIfChanged() {
    guard let outURL = participantsFile else { return }
    let sorted = knownParticipants.sorted()
    if let data = try? JSONEncoder().encode(sorted) {
        try? data.write(to: outURL)
    }
}

// DEBUG=1 in the environment dumps every non-empty AX attribute string this
// traversal encounters (role + attribute + value, deduped, once every ~5s)
// instead of only ever reporting a match for the narrow "is speaking" regex.
// Added specifically because that regex has never once matched anything
// during a real Zoom call in testing — this makes the *actual* AX tree
// content visible so a real fix (matched to what's really there, not
// assumed) can be written, without needing Xcode/Accessibility Inspector.
let debugDump = ProcessInfo.processInfo.environment["DEBUG"] == "1"
var lastDumpAt: Double = -999
var seenDebugStrings = Set<String>()

func debugPrint(_ role: String, _ attr: String, _ value: String, depth: Int) {
    let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty else { return }
    let key = "\(role)|\(attr)|\(trimmed)"
    guard !seenDebugStrings.contains(key) else { return }
    seenDebugStrings.insert(key)
    let indent = String(repeating: "  ", count: min(depth, 8))
    print("[AX-DUMP]\(indent) role=\(role) \(attr)=\"\(trimmed.prefix(120))\"")
}

/// The rare DEBUG dump of a meeting window (role, labels, classes), so a
/// changed app layout can be diagnosed from the per-recording log. Labels only
/// for Zoom's meeting window (it has no classes), and only their shape: names
/// and in-meeting chat never reach the log.
func dumpTree(_ node: TileNode, labels: Bool, depth: Int = 0) {
    if labels { debugPrint(node.role, "label", labelShape(node.label), depth: depth) }
    debugPrint(node.role, "classes", node.classes.joined(separator: " "), depth: depth)
    for child in node.children { dumpTree(child, labels: labels, depth: depth + 1) }
}

/// "Asha Verma, Computer audio muted" -> "_ _, computer audio muted"
func labelShape(_ label: String) -> String {
    let known: Set<String> = ["active", "speaker", "speaking", "is", "audio", "computer", "muted", "unmuted", "video", "on", "off",
                              "host", "me", "you", "guest", "co", "phone", "meeting", "participants", "view", "profile", "s"]
    var shape = "", word = ""
    func flush() { if !word.isEmpty { shape += known.contains(word.lowercased()) ? word.lowercased() : "_"; word = "" } }
    for ch in label { if ch.isLetter || ch.isNumber { word.append(ch) } else { flush(); shape.append(ch) } }
    flush()
    return shape
}

var emittedMeetingTitles = Set<String>()
func emitMeetingTitleOnce(_ title: String) {
    let clean = title.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !clean.isEmpty, !emittedMeetingTitles.contains(clean) else { return }
    emittedMeetingTitles.insert(clean)
    print("MEETING_TITLE: \(clean)")
    fflush(stdout)
}

func extractMeetingTitle(from raw: String, appName: String) -> String? {
    var t = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    if t.isEmpty { return nil }
    
    // Google Meet in browser
    if t.contains("Google Meet") || t.hasPrefix("Meet - ") || t.contains(" — Google Meet") || t.contains(" - Google Meet") {
        t = t.replacingOccurrences(of: " — Google Meet", with: "")
             .replacingOccurrences(of: " - Google Meet", with: "")
             .trimmingCharacters(in: .whitespacesAndNewlines)
        if t.lowercased().hasPrefix("meet - ") && t.count < 20 {
            return nil // Plain room code like "Meet - abc-defg-hij"
        }
    }
    
    // Zoom
    if t.localizedCaseInsensitiveContains("Zoom Meeting") {
        t = t.replacingOccurrences(of: "Zoom Meeting: ", with: "")
             .replacingOccurrences(of: "Zoom Meeting - ", with: "")
             .replacingOccurrences(of: "Zoom Meeting", with: "")
             .trimmingCharacters(in: .whitespacesAndNewlines)
    }
    
    // Microsoft Teams
    if t.contains("| Microsoft Teams") || t.contains("- Microsoft Teams") {
        t = t.replacingOccurrences(of: "| Microsoft Teams", with: "")
             .replacingOccurrences(of: "- Microsoft Teams", with: "")
             .trimmingCharacters(in: .whitespacesAndNewlines)
    }
    
    // Slack
    if t.contains(" - Slack") {
        t = t.replacingOccurrences(of: " - Slack", with: "").trimmingCharacters(in: .whitespacesAndNewlines)
    }
    
    t = t.trimmingCharacters(in: CharacterSet(charactersIn: " -:|•"))
    if t.count >= 4 && t.count <= 70 && !t.lowercased().contains("untitled") {
        return t
    }
    return nil
}

var browserCaptureWarnings: [String: String] = [:]

func captureStatusURL() -> URL? {
    guard let participantFile = participantsFile else { return nil }
    if participantFile.path.hasSuffix("_participants.json") {
        return URL(fileURLWithPath: participantFile.path.replacingOccurrences(of: "_participants.json", with: "_capture_status.json"))
    }
    return participantFile.deletingLastPathComponent().appendingPathComponent("capture_status.json")
}

func recordBrowserCapture(_ browser: String, errorCode: Int?, detail: String? = nil) {
    let message: String
    if let code = errorCode {
        switch code {
        case 12:  // Chromium: "Executing JavaScript through AppleScript is turned off"
            message = "Participant names unavailable in \(browser): turn on View › Developer › Allow JavaScript from Apple Events in \(browser). Speaker turns are still recorded."
        case -1743:  // errAEEventNotPermitted
            message = "Participant names unavailable in \(browser): allow Cora under System Settings › Privacy & Security › Automation › \(browser)."
        default:
            message = "Browser meeting capture unavailable in \(browser) (AppleScript \(code)\(detail.map { ": \($0)" } ?? "")). Accessibility capture is still attempted."
        }
    } else {
        message = ""
    }
    guard browserCaptureWarnings[browser] != message else { return }
    browserCaptureWarnings[browser] = message
    if !message.isEmpty { print("CAPTURE_WARNING: \(message)"); fflush(stdout) }
    let warnings = browserCaptureWarnings.values.filter { !$0.isEmpty }.sorted()
    if let url = captureStatusURL(), let data = try? JSONEncoder().encode(warnings) {
        try? data.write(to: url, options: .atomic)
    }
}

// Raw JS avoids the previous nested newline/selector escaping errors.
// NOTE: this script is flattened onto ONE line before it reaches the browser
// (see scanBrowserGoogleMeet), so it must contain no `//` line comments; use
// /* block comments */ only. tests/test_speaker_watch_js.py checks that.
// Whether a call is live in a Meet or Slack tab comes from liveCall(), the
// snippet shared with the Node detector (src/meeting-detector.js). Edit
// capture/live-call-snippet.js, never the region below; `make build-native`
// regenerates it and test/js/live-call-snippet-drift.test.js guards it.
// BEGIN live-call-snippet (generated from capture/live-call-snippet.js by scripts/gen-live-call-snippet.js; do not edit)
let liveCallSnippetJS = #"""
function liveCall() {
  /* Answers {live, label} for the current tab. Slack hosts get the huddle
     rules; anything else (Meet) gets the leave-call rules. */
  const host = typeof location !== 'undefined' && location.hostname ? String(location.hostname).toLowerCase() : '';
  const text = el => String((el && (el.getAttribute('aria-label') || el.innerText)) || '').trim();
  const buttons = root => Array.from(root.querySelectorAll('button, [role="button"]'));
  if (host === 'slack.com' || host.endsWith('.slack.com')) {
    /* Expanded huddle: participant tiles. Older layouts: a huddle dialog
       holding a Leave/End huddle button, or such a button anywhere. Collapsed
       to the bottom mini-bar: a non-empty huddle_details_title. The content
       container alone does not count as live; the speaker watcher uses it
       only to scope where names are read. */
    const isLeave = b => /^(?:leave|end)(?: the)? huddle/i.test(text(b));
    const isHuddleRoot = r => /huddle/i.test(r.getAttribute('aria-label') || r.getAttribute('data-qa') || r.getAttribute('data-testid') || '');
    const mini = document.querySelector('[data-qa="huddle_details_title"]');
    const live = !!document.querySelector('[data-qa^="huddle_peer_tile_userId_"]')
      || Array.from(document.querySelectorAll('[role="dialog"], [data-qa*="huddle"], [data-testid*="huddle"]')).some(r => isHuddleRoot(r) && buttons(r).some(isLeave))
      || buttons(document).some(isLeave)
      || String((mini && mini.innerText) || '').trim() !== '';
    return { live, label: 'Slack Huddle' };
  }
  if (host === 'zoom.us' || host.endsWith('.zoom.us')) {
    /* Zoom web client: joined means the footer Leave/End control exists; the
       pre-join screen and the /j/ launch page have only Join/Launch buttons.
       Since Nov 2026 app.zoom.us/wc runs the whole client in a same-origin
       iframe, so the tab and its readable iframes are all asked. */
    const docs = [document].concat(Array.from(document.querySelectorAll('iframe')).map(f => {
      try { return f.contentDocument; } catch (e) { return null; }
    }).filter(Boolean));
    const live = docs.some(d => !!d.querySelector('button.footer__leave-btn, .footer__leave-btn-container button')
      || buttons(d).some(b => /^(?:leave|end)(?: the)?(?: meeting)?$/i.test(text(b))));
    return { live, label: 'Zoom' };
  }
  /* Meet: joined means a Leave call control exists; the green room has none.
     Only "Leave call" counts: other controls say Leave too (Leave feedback). */
  const live = !!document.querySelector('button[aria-label^="Leave call"], [data-tooltip^="Leave call"]')
    || buttons(document).some(b => /^(?:leave|end)(?: the)? call/i.test(text(b)));
  return { live, label: 'Google Meet' };
}
"""#
// END live-call-snippet

let googleMeetSnapshotJS = #"""
(() => {
    \#(liveCallSnippetJS)
    const names = new Set();
    const speaking = new Set();
    const clean = value => (value || '').trim();
    const explicitName = label => {
        const match = clean(label).match(/^More options for (.+)$/i);
        return match ? match[1].trim() : '';
    };
    const tileName = tile => {
        if (!tile) return '';
        const control = tile.querySelector('[aria-label^="More options for "]');
        const explicit = explicitName(control && control.getAttribute('aria-label'));
        if (explicit) return explicit;
        const name = tile.getAttribute('data-self-name') || tile.getAttribute('data-participant-name');
        if (name) return clean(name);
        return clean((tile.innerText || '').split(/\n/)[0]);
    };
    /* Slack in a browser: accept only a huddle dialog/container with a leave */
    /* control. A DM tab title and message authors are not call participants. */
    const host = typeof location !== 'undefined' ? location.hostname : 'meet.google.com';
    const slack = host === 'app.slack.com' || host.endsWith('.slack.com');
    /* Zoom web client: names from video tiles and the participants panel; */
    /* the active-speaker tile gives the current speaker. */
    if (host === 'zoom.us' || host.endsWith('.zoom.us')) {
        /* app.zoom.us/wc (Nov 2026) runs the client in a same-origin iframe: */
        /* read the tab and every readable iframe. A tile's name is the first */
        /* line of its video-avatar footer (speaker bar, gallery, share view). */
        const docs = [document].concat([...document.querySelectorAll('iframe')].map(f => {
            try { return f.contentDocument; } catch (e) { return null; }
        }).filter(Boolean));
        const zoomName = el => clean(String((el && el.innerText) || '').split(/\n/)[0]).replace(/\s*\((?:host|co-host|me|guest)[^)]*\)\s*$/i, '');
        docs.forEach(d => {
            d.querySelectorAll('.participants-item__display-name, .video-avatar__avatar-name, [class*="avatar-name"], .video-avatar__avatar-footer').forEach(el => {
                const name = zoomName(el);
                if (name && name.length <= 60) names.add(name);
            });
            const activeTile = d.querySelector('.speaker-active-container__video-frame .video-avatar__avatar-footer, .speaker-active-container__video-frame .video-avatar__avatar-name, [class*="speaker-active"] [class*="avatar-name"]');
            if (activeTile && zoomName(activeTile)) { names.add(zoomName(activeTile)); speaking.add(zoomName(activeTile)); }
        });
        const zoomTitle = docs.map(d => d.title).find(t => t && !/^zoom$/i.test(t)) || document.title;
        return JSON.stringify({active: liveCall().live, participants: [...names], speaking_names: [...speaking], meeting_title: zoomTitle});
    }
    let scope = document;
    let slackTitle = '';
    if (slack) {
        /* Slack huddle UI (2026-11): one tile per participant,
           data-qa="huddle_peer_tile_userId_<id>", inside
           data-qa="huddle_window_content_container"; names appear as
           aria-label "<Name>'s profile" and as avatar alt text; the huddle's own
           title sits in data-qa="huddle_window_titlebar_title". Older layouts
           expose a dialog labelled "Huddle" with a "Leave huddle" button and
           "View <Name> profile" labels; both shapes are accepted. A DM tab
           without a huddle has neither, so it is never a live call. */
        const tiles = [...document.querySelectorAll('[data-qa^="huddle_peer_tile_userId_"]')];
        const isLeave = button => /^(?:leave|end)(?: the)? huddle/i.test(button.getAttribute('aria-label') || button.innerText || '');
        const roots = [...document.querySelectorAll('[role="dialog"], [data-qa*="huddle"], [data-testid*="huddle"]')];
        const dialog = roots.find(root => /huddle/i.test(root.getAttribute('aria-label') || root.getAttribute('data-qa') || root.getAttribute('data-testid') || '') &&
            [...root.querySelectorAll('button, [role="button"]')].some(isLeave));
        /* Prefer the content container by data-qa, then the tiles' grid, then the
           dialog; never the first class match in document order (that is the
           title bar's resize button, which holds no names). */
        const container = document.querySelector('[data-qa="huddle_window_content_container"]')
            || (tiles[0] && typeof tiles[0].closest === 'function' ? tiles[0].closest('[data-qa="huddle_grid_component"], [class*="p-huddle_window_content"]') : null)
            || dialog || null;
        /* Collapsed huddle (bottom mini-bar, or popped out to its own window):
           no tiles in this tab, only data-qa="huddle_details_title" reading
           "Huddle with <Name>[, <Name> and <Name>]". A DM huddle names the
           other party there; "Huddle in #channel" names nobody. */
        const miniEl = document.querySelector('[data-qa="huddle_details_title"]');
        const miniTitle = clean(miniEl && miniEl.innerText);
        /* Live or not is the shared liveCall() decision; the rest only gathers names. */
        if (!liveCall().live) return JSON.stringify({active: false, participants: [], speaking_names: [], meeting_title: ''});
        scope = container || document;
        const profileRe = /^(?:View )?(.+?)(?:['’]s)? profile$/i;
        scope.querySelectorAll('[aria-label]').forEach(el => {
            const match = clean(el.getAttribute('aria-label')).match(profileRe);
            if (match) names.add(match[1].trim());
        });
        tiles.forEach(tile => {
            tile.querySelectorAll('img[alt]').forEach(img => {
                const alt = clean(img.alt);
                if (alt && alt.length <= 60 && !/avatar|image|photo|emoji/i.test(alt)) names.add(alt);
            });
            const profile = [...tile.querySelectorAll('[aria-label]')].map(el => clean(el.getAttribute('aria-label')).match(profileRe)).find(Boolean);
            if (profile && tile.querySelectorAll('.p-huddle_peer_tile__overlay--active_speaker').length) speaking.add(profile[1].trim());
            const label = clean(tile.getAttribute('aria-label'));
            if (/speaking/i.test(label)) {
                const who = label.replace(/\s*(?:is\s+)?speaking.*$/i, '').trim();
                if (who) { names.add(who); speaking.add(who); }
            }
        });
        const titleEl = document.querySelector('[data-qa="huddle_window_titlebar_title"]');
        slackTitle = clean(titleEl && titleEl.innerText) || miniTitle;
        if (!tiles.length && miniTitle) {
            const withMatch = miniTitle.match(/^Huddle with (.+)$/i);
            if (withMatch) {
                withMatch[1].split(/,\s*|\s+and\s+/).map(clean).forEach(name => { if (name && name.length <= 60) names.add(name); });
            }
        }
    }
    scope.querySelectorAll('[data-participant-id]').forEach(tile => {
        const name = tileName(tile);
        if (name && name.length <= 60 && !name.includes(':')) {
            names.add(name);
            if (tile.querySelector('.kssMZb, .BlxGDf')) speaking.add(name);
        }
    });
    scope.querySelectorAll('[aria-label^="More options for "]').forEach(el => {
        const name = explicitName(el.getAttribute('aria-label'));
        if (name) names.add(name);
    });
    scope.querySelectorAll('[aria-label]').forEach(el => {
        const label = clean(el.getAttribute('aria-label'));
        const match = label.match(/^(.+?) is speaking[.!]?$/i) ||
                      label.match(/^(.+?)\s*\((?:is\s+)?speaking\)$/i) ||
                      label.match(/^speaking:\s*(.+)$/i);
        if (match) { names.add(match[1].trim()); speaking.add(match[1].trim()); }
        else if (/^(?:is )?speaking$/i.test(label)) {
            const name = tileName(el.closest('[data-participant-id]'));
            if (name) { names.add(name); speaking.add(name); }
        }
    });
    const title = document.querySelector('[data-meeting-title], [data-call-title]');
    const active = liveCall().live;
    return JSON.stringify({active, participants: [...names], speaking_names: [...speaking], meeting_title: slackTitle || (title ? title.innerText.trim() : document.title)});
})()
"""#

/// Compiled once per browser: doing it for every scan cost time and memory all call long.
var browserScripts: [String: NSAppleScript] = [:]
func browserScript(_ browserName: String) -> NSAppleScript? {
    if let ready = browserScripts[browserName] { return ready }
    let escapedJS = googleMeetSnapshotJS.replacingOccurrences(of: "\\", with: "\\\\")
                                         .replacingOccurrences(of: "\"", with: "\\\"")
                                         .replacingOccurrences(of: "\n", with: " ")
    // Safari's dictionary words this differently from the Chromium browsers'.
    let runJS = browserName.localizedCaseInsensitiveContains("Safari") ? "do JavaScript js in t" : "execute t javascript js"
    // A hung browser must cost this scan its answer, not two minutes of the call.
    let scriptText = """
    with timeout of 2 seconds
    tell application "\(browserName)"
        set js to "\(escapedJS)"
        set snapshots to ""
        -- A window without tabs (PWA, devtools, picture-in-picture) or one tab
        -- refusing JS must not abort the whole scan, hence the nested trys.
        repeat with w in windows
            try
                repeat with t in tabs of w
                    set u to URL of t
                    if u starts with "https://meet.google.com/" or u starts with "https://app.slack.com/" or u contains "zoom.us/wc/" then
                        try
                            set snapshots to snapshots & (\(runJS)) & linefeed
                        on error number n
                            set snapshots to snapshots & "ERR:" & n & linefeed
                        end try
                    end if
                end repeat
            end try
        end repeat
        return snapshots
    end tell
    end timeout
    """
    let script = NSAppleScript(source: scriptText)
    browserScripts[browserName] = script
    return script
}

func scanBrowserGoogleMeet(browserName: String, into reading: inout TileReading) {
    guard let appleScript = browserScript(browserName) else { return }
    var error: NSDictionary?
    let result = appleScript.executeAndReturnError(&error)
    if error != nil { browserScripts[browserName] = nil }   // the browser may have been restarted: start afresh
    let lines = (result.stringValue ?? "").components(separatedBy: .newlines)
    let tabErrors = lines.filter { $0.hasPrefix("ERR:") }.compactMap { Int($0.dropFirst(4)) }
    let scriptError = error.map { $0["NSAppleScriptErrorNumber"] as? Int ?? 0 }
    let anySnapshot = lines.contains { $0.hasPrefix("{") }
    let scriptMessage = error.flatMap { $0["NSAppleScriptErrorMessage"] as? String }
    recordBrowserCapture(browserName, errorCode: scriptError ?? (anySnapshot ? nil : tabErrors.first), detail: scriptMessage)
    guard error == nil else { return }
    let snapshots = lines.compactMap { line -> [String: Any]? in
        guard let data = line.data(using: .utf8) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }
    for parsed in snapshots where parsed["active"] as? Bool == true {

    if let title = parsed["meeting_title"] as? String, let cleanTitle = extractMeetingTitle(from: title, appName: browserName) {
        emitMeetingTitleOnce(cleanTitle)
    }
    for raw in parsed["participants"] as? [String] ?? [] {
        if let person = tilePerson(raw) { reading.add(person.name, isSelf: person.isSelf, speaking: false) }
    }
    for raw in parsed["speaking_names"] as? [String] ?? [] {
        if let person = tilePerson(raw) { reading.add(person.name, isSelf: person.isSelf, speaking: true) }
    }
}
}

// The one-shot probe walks Slack's whole AX tree under a hard 4 s timeout:
// past this deadline the walk stops and the probe exits non-zero (a failed
// check for the caller, never "no huddle"). nil = no deadline (the watcher).
var probeDeadline: Date? = nil
var probeTimedOut = false

func probeDeadlinePassed() -> Bool {
    guard let deadline = probeDeadline else { return false }
    if Date() > deadline { probeTimedOut = true }
    return probeTimedOut
}

// The in-meeting Zoom window is titled "Zoom Meeting" (or "Zoom Webinar").
// Join Meeting / Schedule Meeting dialogs, the home window and chat-like
// "Meeting ..." titles are not a meeting in progress.
func isZoomMeetingWindowTitle(_ title: String) -> Bool {
    let t = title.trimmingCharacters(in: .whitespaces).lowercased()
    return t == "zoom meeting" || t == "zoom webinar"
}

/// A huddle is a part named for one that holds a "leave huddle" control. Every element is
/// asked once, in one question, and outside a huddle what lies inside a button or a text is not asked at all.
struct HuddleSearch<Node> {
    let read: (Node) -> (role: String, labels: [String], children: [Node])?
    var outOfTime: () -> Bool = { false }
    static var parts: Set<String> { ["AXGroup", "AXWindow", "AXDialog", "AXWebArea"] }
    static var leaves: Set<String> { ["AXButton", "AXStaticText", "AXImage", "AXLink", "AXCheckBox", "AXTextField", "AXTextArea"] }

    func found(in node: Node, inside: Bool = false, depth: Int = 0) -> Bool {
        if depth > 56 || outOfTime() { return false }
        guard let (role, raw, children) = read(node) else { return false }
        let labels = raw.map { $0.lowercased() }
        let named = inside || Self.parts.contains(role) && labels.contains {
            $0.contains("huddle") && !$0.contains("start a huddle") && !$0.contains("start huddle") && !$0.contains("huddle history")
        }
        if named, labels.contains(where: { $0.contains("leave huddle") || $0.contains("leave the huddle") || $0.contains("end huddle") }) { return true }
        if !named && Self.leaves.contains(role) { return false }
        return children.contains { found(in: $0, inside: named, depth: depth + 1) }
    }
}

let huddleQuestion = [kAXRoleAttribute, kAXTitleAttribute, kAXDescriptionAttribute, kAXChildrenAttribute] as CFArray
var probeNodes = 0
let slackHuddleSearch = HuddleSearch<AXUIElement>(read: { element in
    probeNodes += 1
    var ref: CFArray?
    let result = AXUIElementCopyMultipleAttributeValues(element, huddleQuestion, AXCopyMultipleAttributeOptions(), &ref)
    if result == .cannotComplete { probeTimedOut = true }
    guard result == .success, let v = ref as? [AnyObject], v.count == 4 else { return nil }
    return (v[0] as? String ?? "", [v[1], v[2]].compactMap { $0 as? String }, v[3] as? [AXUIElement] ?? [])
}, outOfTime: probeDeadlinePassed)

let browserApps = ["Brave Browser", "Google Chrome", "Arc", "Safari", "Microsoft Edge", "Firefox"]
let callApps = ["zoom.us", "Microsoft Teams", "Slack", "Webex"]

/// Whether a window can hold a call. Tiles are matched by their own markup, so
/// this only spares walking windows that cannot: a call page's title is often
/// just the meeting's name in Teams, which is why Teams windows all qualify.
func mayHoldCall(app: String, title: String) -> Bool {
    let t = title.lowercased()
    if browserApps.contains(where: { app.caseInsensitiveCompare($0) == .orderedSame }) {
        return ["meet", "huddle", "slack", "teams", "zoom", "webex"].contains { t.contains($0) }
    }
    if app.localizedCaseInsensitiveContains("zoom") { return t.contains("meeting") || t.contains("webinar") }
    return true
}

var ownNameSeen: String? = nil

func scanMeetingApps() {
    let now = elapsedSeconds()
    var running = NSWorkspace.shared.runningApplications.filter {
        guard let name = $0.localizedName else { return false }
        return (browserApps + callApps).contains { name.caseInsensitiveCompare($0) == .orderedSame }
    }
    if let call = running.firstIndex(where: { callPlace.isCall($0.processIdentifier, at: now) }) {
        running = [running[call]]   // walking the others would slow them, and this Mac, for nothing
    }

    let dumpingThisPass = debugDump && (now - lastDumpAt >= 5.0)
    if dumpingThisPass {
        lastDumpAt = now
        print("[AX-DUMP] --- scan at \(formatTimestamp(now)): \(running.count) candidate app(s): \(running.compactMap { $0.localizedName }) ---")
    }

    var reading = TileReading()
    var source = ""
    var sampledAt = now   // when the call app was read, not when a slow scan ended
    for app in running {
        let readingFrom = elapsedSeconds()
        let appName = app.localizedName ?? "App"
        let isBrowser = browserApps.contains { appName.caseInsensitiveCompare($0) == .orderedSame }
        var found = TileReading()
        if isBrowser && appName != "Firefox" { scanBrowserGoogleMeet(browserName: appName, into: &found) }

        let axApp = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(axApp, 0.5)
        if treeWaker.shouldAsk(app.processIdentifier, at: now) {
            AXUIElementSetAttributeValue(axApp, "AXEnhancedUserInterface" as CFString, true as CFTypeRef)
            AXUIElementSetAttributeValue(axApp, "AXManualAccessibility" as CFString, true as CFTypeRef)
        }
        var largestTree = 0
        var windowsWithPeople = 0

        if let part = callPlace.partToRead(app.processIdentifier, at: now) {
            AXUIElementSetMessagingTimeout(part, 0.5)
            var copier = TreeCopier(deadline: Date().addingTimeInterval(1.5))
            let tiles = readTiles(copier.copy(part), labels: callPlace.labels)
            if !copier.truncated, !tiles.people.isEmpty {
                for (name, isSelf) in tiles.people { found.add(name, isSelf: isSelf, speaking: tiles.speaking.contains(name)) }
                found.selfSpeaking = found.selfSpeaking || tiles.selfSpeaking
                callPlace.saw(app.processIdentifier, found, at: now)
                (reading, sampledAt, source) = (found, readingFrom, isBrowser ? "Browser meeting" : appName)
                break
            }
            callPlace.part = nil   // the window changed: read it whole again
        }

        var windowsVal: AnyObject?
        let windowsResult = AXUIElementCopyAttributeValue(axApp, kAXWindowsAttribute as CFString, &windowsVal)
        if dumpingThisPass && windowsResult != .success {
            print("[AX-DUMP] \(appName): could not read windows (AXError \(windowsResult.rawValue)) — likely missing/blocked Accessibility permission for this specific app")
        }
        for win in windowsVal as? [AXUIElement] ?? [] {
            var titleVal: AnyObject?
            AXUIElementCopyAttributeValue(win, kAXTitleAttribute as CFString, &titleVal)
            let title = (titleVal as? String) ?? ""
            guard mayHoldCall(app: appName, title: title) else {
                if dumpingThisPass { print("[AX-DUMP] \(appName): a window skipped, its title names no call") }
                continue
            }
            var copier = TreeCopier(deadline: Date().addingTimeInterval(1.5))
            let walkFrom = Date()
            let tree = copier.copy(win)
            let slow = Date().timeIntervalSince(walkFrom) > CallPlace.slowWalk
            largestTree = max(largestTree, 8000 - copier.nodesLeft)
            let tiles = readTiles(tree, labels: labelTrust(app: appName, title: title))
            if dumpingThisPass {
                print("[AX-DUMP] \(appName): \(8000 - copier.nodesLeft) nodes\(copier.truncated ? " (cut short)" : ""), \(tiles.people.count) people, \(tiles.speaking.count) speaking")
            }
            guard !tiles.people.isEmpty || tiles.selfSpeaking else { continue }
            callPlace.saw(app.processIdentifier, tiles, at: now)
            if slow, !tiles.people.isEmpty {
                callPlace.labels = labelTrust(app: appName, title: title)
                (callPlace.part, callPlace.wholeAt) = (tilesPart(tree, labels: callPlace.labels)?.element, elapsedSeconds())
            } else { callPlace.part = nil }
            windowsWithPeople += 1
            if windowsWithPeople > 1 { callPlace.part = nil }   // one part cannot speak for two windows
            if dumpingThisPass { dumpTree(tree, labels: appName == "zoom.us") }
            if let cleanTitle = extractMeetingTitle(from: title, appName: appName) { emitMeetingTitleOnce(cleanTitle) }
            for (name, isSelf) in tiles.people { found.add(name, isSelf: isSelf, speaking: tiles.speaking.contains(name)) }
            found.selfSpeaking = found.selfSpeaking || tiles.selfSpeaking
        }
        treeWaker.saw(app.processIdentifier, largestTree: largestTree)
        // One call at a time: the first app that shows people is the call.
        if !found.people.isEmpty || found.selfSpeaking {
            callPlace.saw(app.processIdentifier, found, at: now)
            reading = found
            sampledAt = readingFrom
            source = isBrowser ? "Browser meeting" : appName
            break
        }
        callPlace.lost(app.processIdentifier)
    }

    // The user goes by one name whatever the app calls them ("You", "Asha (me)").
    let configured = ProcessInfo.processInfo.environment["CORA_SELF_NAME"] ?? ""
    if ownNameSeen == nil { ownNameSeen = reading.people.first { $0.value && $0.key != "You" }?.key }
    let ownName = !configured.isEmpty ? configured : (ownNameSeen ?? "You")
    var speaking: [String: Bool] = [:]
    for (name, isSelf) in reading.people {
        let shown = isSelf ? ownName : name
        if shown != "You", knownParticipants.insert(shown).inserted { saveParticipantsIfChanged() }
        if reading.speaking.contains(name) { speaking[shown] = isSelf }
    }
    if reading.selfSpeaking { speaking[ownName] = true }
    updateSpeakers(speaking, from: source, at: sampledAt)
}

// One-shot liveness probe (`speaker-watch --probe`): the same Accessibility
// checks scanMeetingApps runs (Zoom: a window titled "Meeting"; Slack: a huddle
// root with a leave control), answered once as a single JSON line, then exit.
// {"ax":"ok"|"untrusted","zoomMeeting":bool,"slackHuddle":bool}. "untrusted" =
// Accessibility is not granted (AXError -25211 / apiDisabled), so the caller
// falls back to process-only. The caller enforces the 4 s hard timeout.
/// Whether any app uses the default microphone. Without one there is no huddle to look for.
func microphoneInUse() -> Bool {
    var device = AudioDeviceID(0), size = UInt32(MemoryLayout<AudioDeviceID>.size)
    var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultInputDevice, mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &device) == noErr else { return true }
    var running: UInt32 = 0
    size = UInt32(MemoryLayout<UInt32>.size)
    address.mSelector = kAudioDevicePropertyDeviceIsRunningSomewhere
    return AudioObjectGetPropertyData(device, &address, 0, nil, &size, &running) != noErr || running != 0
}

func runProbe() -> Never {
    let started = Date()
    probeDeadline = started.addingTimeInterval(3.2)
    AXUIElementSetMessagingTimeout(AXUIElementCreateSystemWide(), 1)   // for every element; the default is 6 s
    var zoomMeeting = false
    var slackHuddle = false
    var untrusted = !AXIsProcessTrusted()
    for app in NSWorkspace.shared.runningApplications {
        guard let name = app.localizedName else { continue }
        let isZoom = name.localizedCaseInsensitiveCompare("zoom.us") == .orderedSame
        let isSlack = name.localizedCaseInsensitiveCompare("Slack") == .orderedSame
        if !isZoom && !isSlack { continue }
        let axApp = AXUIElementCreateApplication(app.processIdentifier)
        var windowsVal: AnyObject?
        let result = AXUIElementCopyAttributeValue(axApp, kAXWindowsAttribute as CFString, &windowsVal)
        if result == .apiDisabled { untrusted = true; continue }
        if result == .cannotComplete { probeTimedOut = true; continue }   // no answer is not "no call"
        guard result == .success, let windows = windowsVal as? [AXUIElement] else { continue }
        let titled = windows.map { win -> (AXUIElement, String) in
            var titleVal: AnyObject?
            AXUIElementCopyAttributeValue(win, kAXTitleAttribute as CFString, &titleVal)
            return (win, (titleVal as? String) ?? "")
        }
        if isZoom, titled.contains(where: { isZoomMeetingWindowTitle($0.1) }) { zoomMeeting = true }
        // The huddle's own window first: it is small, and its title says what it is.
        if isSlack {
            let ordered = titled.filter { $0.1.lowercased().contains("huddle") } + titled.filter { !$0.1.lowercased().contains("huddle") }
            var largest = 0
            slackHuddle = ordered.contains { probeNodes = 0; defer { largest = max(largest, probeNodes) }; return slackHuddleSearch.found(in: $0.0) }
            // Slack shows its windows' contents only once asked, some 2 s later. Until then they look empty,
            // which says nothing about a huddle: ask, and let this check count as failed.
            if !slackHuddle && !titled.isEmpty && largest <= TreeWaker.emptyTreeNodes && microphoneInUse() {
                AXUIElementSetAttributeValue(axApp, "AXManualAccessibility" as CFString, true as CFTypeRef)
                probeTimedOut = true
            }
        }
    }
    let elapsedMs = Int(Date().timeIntervalSince(started) * 1000)
    FileHandle.standardError.write(Data("[probe] elapsed \(elapsedMs)ms\(probeTimedOut ? " (deadline hit)" : "")\n".utf8))
    if probeTimedOut && !zoomMeeting && !slackHuddle { exit(2) }   // a call that was found counts, whatever was left unread
    if untrusted {
        print("{\"ax\":\"untrusted\",\"zoomMeeting\":false,\"slackHuddle\":false}")
    } else {
        print("{\"ax\":\"ok\",\"zoomMeeting\":\(zoomMeeting),\"slackHuddle\":\(slackHuddle)}")
    }
    fflush(stdout)
    exit(0)
}

// `--permissions`: what macOS allows Cora right now, as one JSON line. Cora itself
// keeps the Screen Recording answer it got at launch; a new process gets today's.
// `--ask-screen` / `--ask-accessibility` first show the system prompt.
if CommandLine.arguments.contains("--permissions") {
    if CommandLine.arguments.contains("--ask-screen") { _ = CGRequestScreenCaptureAccess() }
    if CommandLine.arguments.contains("--ask-accessibility") {
        _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
    }
    print("{\"screen\":\(CGPreflightScreenCaptureAccess()),\"accessibility\":\(AXIsProcessTrusted())}")
    exit(0)
}

if CommandLine.arguments.contains("--self-test") {
    precondition(extractParticipantName("More options for Jane R.T.") == "Jane R.T.")
    precondition(extractParticipantName("Video settings") == nil)
    precondition(!isValidPersonName("Video settings"))
    precondition(!isValidPersonName("Participant"))
    precondition(extractParticipantName("View Jane Doe profile") == "Jane Doe")
    precondition(extractParticipantName("Audio settings") == nil)
    precondition(findSpeakingInText("Jane Doe is speaking") == "Jane Doe")
    precondition(findSpeakingInText("Speaking: Jane Doe") == "Jane Doe")
    precondition(findSpeakingInText("Jane Doe (speaking)") == "Jane Doe")
    precondition(findSpeakingInText("Jane Doe, Computer audio unmuted, active speaker") == "Jane Doe")
    precondition(findSpeakingInText("Speaking") == nil)
    precondition(isZoomMeetingWindowTitle("Zoom Meeting"))
    precondition(isZoomMeetingWindowTitle("Zoom Webinar"))
    precondition(!isZoomMeetingWindowTitle("Join Meeting"))
    precondition(!isZoomMeetingWindowTitle("Schedule Meeting"))
    precondition(!isZoomMeetingWindowTitle("Meeting Chat"))
    precondition(!isZoomMeetingWindowTitle("Zoom Workplace"))
    precondition(isValidPersonName("Jane Abbott"))
    precondition(!isValidPersonName("Meeting Bot"))
    precondition(tilePerson("Jane Doe (Host, me)")! == ("Jane Doe", true))
    precondition(tilePerson("Jane Doe (she/her) (Guest)")! == ("Jane Doe", false))
    var turns = SpeakerTracker()
    precondition(turns.update(["Asha": false], app: "x", at: 1) == ["Asha"])
    precondition(turns.update(["Asha": false, "Ravi": false], app: "x", at: 1.5) == ["Ravi"])
    precondition(turns.update([:], app: "x", at: 2) == [])            // a blink
    precondition(turns.update(["Ravi": false], app: "x", at: 2.5) == [])
    _ = turns.update([:], app: "x", at: 9)                            // long silence ends both
    turns.finish(at: 20)
    precondition(turns.events.map { [$0.start_sec, $0.end_sec] } == [[1, 2], [1.5, 3]])
    let moved = onAudioClock(SpeakerEvent(start_sec: 5, end_sec: 8, speaker_name: "Asha", source_app: "x"), offset: 1.4)!
    precondition(abs(moved.start_sec - 3.6) < 0.001 && abs(moved.end_sec - 6.6) < 0.001)
    precondition(labelTrust(app: "Slack", title: "general (Channel) - Acme - Slack") == .none)
    precondition(labelTrust(app: "zoom.us", title: "Zoom Meeting") == .all)
    precondition(mayHoldCall(app: "Microsoft Teams", title: "Weekly sync | Microsoft Teams"))
    precondition(!mayHoldCall(app: "Safari", title: "News"))
    precondition(labelShape("Asha Verma, Computer audio muted") == "_ _, computer audio muted")
    precondition(tilePerson("Asha Verma's profile")?.name == "Asha Verma" && tilePerson("Presenting") == nil)
    var waker = TreeWaker()
    let asks = stride(from: 0.0, to: 12, by: 0.5).filter { t in
        let ask = waker.shouldAsk(7, at: t)
        waker.saw(7, largestTree: 13)
        return ask
    }
    precondition(asks == [0, 10])                                     // quiet long enough to switch on
    waker.saw(7, largestTree: 700)
    precondition(!waker.shouldAsk(7, at: 60) && waker.shouldAsk(8, at: 60))
    func n(_ role: String, _ label: String = "", _ children: [TileNode] = []) -> TileNode {
        var node = TileNode(); node.role = role; node.label = label; node.children = children; return node
    }
    var asked = 0
    func huddle(_ tree: TileNode) -> Bool {
        asked = 0
        return HuddleSearch<TileNode>(read: { asked += 1; return ($0.role, [$0.label], $0.children) }).found(in: tree)
    }
    let leave = n("AXButton", "Leave huddle", [n("AXStaticText", "Leave")])
    let chat = n("AXList", "", (0..<200).map { _ in n("AXGroup", "", [n("AXButton", "React", [n("AXImage"), n("AXStaticText")])]) })
    precondition(huddle(n("AXWindow", "general - Slack", [chat, n("AXGroup", "Huddle in general", [n("AXGroup", "", [leave])])])))
    precondition(huddle(n("AXWindow", "Huddle with Asha", [n("AXWebArea", "", [leave])])))
    precondition(!huddle(n("AXWindow", "general - Slack", [chat, n("AXGroup", "Start a huddle", [n("AXButton", "Start huddle")])])))
    precondition(asked == 404)                                        // 804 elements: nothing inside a button is asked
    precondition(!huddle(n("AXWindow", "general - Slack", [n("AXGroup", "Huddle notes", [n("AXStaticText", "It ended")])])))
    precondition(!huddle(n("AXWindow", "general - Slack", [leave])))  // a stray control in no huddle
    var place = CallPlace()
    precondition(!place.isCall(7, at: 1))
    var tiles = TileReading()
    tiles.add("Asha", isSelf: false, speaking: false)
    place.saw(7, tiles, at: 1)
    precondition(!place.isCall(7, at: 2))                             // names alone do not make a call
    tiles.add("Asha", isSelf: false, speaking: true)
    place.saw(7, tiles, at: 1)
    precondition(place.isCall(7, at: 10) && !place.isCall(8, at: 10) && !place.isCall(7, at: 12))
    precondition(place.partToRead(7, at: 2) == nil)
    place.lost(8)
    precondition(place.isCall(7, at: 2))
    place.lost(7)
    precondition(!place.isCall(7, at: 2))
    precondition(huddle(n("AXWindow", "Huddle with Asha", [n("AXButton", "", [n("AXGroup", "Leave huddle")])])))
    func tile(_ who: String) -> TileNode {
        var node = n("AXCell", "", [n("AXButton", "\(who)’s profile")]); node.classes = ["p-huddle_peer_tile"]; return node
    }
    let grid = n("AXList", "grid", [tile("Asha Verma"), tile("Ravi Rao")])
    precondition(tilesPart(n("AXWindow", "", [n("AXGroup"), n("AXGroup", "", [grid])]), labels: .none)?.label == "grid")
    precondition(tilesPart(n("AXWindow", "", [n("AXGroup", "", [tile("Asha Verma")])]), labels: .none) == nil)
    precondition(tilesPart(n("AXWindow", "both", [grid, grid]), labels: .none)?.label == "both")
    print("Speaker watcher parser checks passed")
    exit(0)
}

if CommandLine.arguments.contains("--probe") { runProbe() }

// `--parse-tree <file.json>`: the tile rules on a saved tree, for tests.
if let i = CommandLine.arguments.firstIndex(of: "--parse-tree"), i + 1 < CommandLine.arguments.count {
    guard let data = FileManager.default.contents(atPath: CommandLine.arguments[i + 1]),
          let tree = try? JSONDecoder().decode(TileNode.self, from: data) else { exit(2) }
    let trust = CommandLine.arguments.count > i + 2 ? LabelTrust(rawValue: CommandLine.arguments[i + 2]) : nil
    let r = readTiles(tree, labels: trust ?? .all)
    let out: [String: Any] = ["people": r.people.keys.sorted(), "self": r.people.filter { $0.value }.keys.sorted(),
                              "speaking": r.speaking.sorted(), "selfSpeaking": r.selfSpeaking]
    print(String(data: try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]), encoding: .utf8)!)
    exit(0)
}

// Main execution
let args = CommandLine.arguments
if args.count > 1 {
    outputFile = URL(fileURLWithPath: args[1])
    participantsFile = participantsFileURL(from: outputFile!)
}

print("Cora Native Accessibility Speaker Watcher active.")
if let out = outputFile {
    print("Timeline output target: \(out.path)")
}
if let pOut = participantsFile {
    print("Participants output target: \(pOut.path)")
}
print("Listening for meeting speaker UI changes... (Press Ctrl+C to stop)")
fflush(stdout)

DispatchQueue.global(qos: .utility).async {
    while let line = readLine() {
        let parts = line.split(separator: " ")
        guard parts.count == 2, parts[0] == "ANCHOR", let epoch = Double(parts[1]) else { continue }
        DispatchQueue.main.async { if audioAnchor == nil { audioAnchor = elapsedSeconds() - (Date().timeIntervalSince1970 - epoch) } }
    }
}

var restUntil = Date.distantPast
let timer = Timer.scheduledTimer(withTimeInterval: SpeakerTracker.scanInterval, repeats: true) { _ in
    guard Date() >= restUntil else { return }
    let from = Date()
    scanMeetingApps()
    // Back-to-back scans would leave a struggling call app no time of its own; a scan that fits
    // its half second keeps the full pace, since every sample missed can be a word misnamed.
    if Date().timeIntervalSince(from) > SpeakerTracker.scanInterval { restUntil = Date().addingTimeInterval(0.2) }
}
RunLoop.current.add(timer, forMode: .default)
// If Cora itself is gone (a crash), finish as after a normal stop: never go on with no app on screen.
// src/main.js sets CORA_APP_PID; a helper started by hand has none and runs on.
let coraPID = ProcessInfo.processInfo.environment["CORA_APP_PID"].flatMap { Int32($0) }
let coraEnded = coraPID.map { DispatchSource.makeProcessSource(identifier: $0, eventMask: .exit, queue: .main) }
coraEnded?.setEventHandler { kill(getpid(), SIGINT) }
coraEnded?.resume()
if let coraPID, kill(coraPID, 0) != 0 { kill(getpid(), SIGINT) }   // gone before the watch began

RunLoop.current.run()
