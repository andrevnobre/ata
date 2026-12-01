// Reads the Mac's calendars (EventKit: iCloud, Google, Exchange… whatever is set up
// in Calendar.app) to know which meeting is happening and who is invited.
//
//  - A few minutes before a 1:1, `onUpcoming` fires so the app can prepare a briefing.
//  - When recording starts, `current()` gives the meeting's title and invitees, which
//    the pipeline uses for the note title and to name the voices.

import EventKit
import Foundation

struct CalendarMeeting {
    struct Person { let name: String; let email: String? }

    let id: String
    let title: String
    let start: Date
    let end: Date
    let others: [Person]  // invitees other than me, people only (no rooms)

    var isOneOnOne: Bool {
        others.count == 1 || title.range(of: #"\b(1[:\-x]1|1on1|one[ -]on[ -]one)\b"#,
                                         options: [.regularExpression, .caseInsensitive]) != nil
    }
}

@MainActor
final class CalendarWatcher {
    var onUpcoming: ((CalendarMeeting) -> Void)?
    private(set) var authorized = false
    private let store = EKEventStore()
    private var timer: Timer?
    private var notified = Set<String>()
    static let leadTime: TimeInterval = 5 * 60

    func start() {
        guard timer == nil else { return }
        store.requestFullAccessToEvents { [weak self] granted, _ in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self else { return }
                    self.authorized = granted
                    NSLog("ata: calendar access %@", granted ? "granted" : "denied")
                    guard granted, self.timer == nil else { return }
                    let timer = Timer(timeInterval: 60, repeats: true) { [weak self] _ in
                        MainActor.assumeIsolated { self?.check() }
                    }
                    RunLoop.main.add(timer, forMode: .common)
                    self.timer = timer
                    self.check()
                }
            }
        }
    }

    func stop() {
        timer?.invalidate()
        timer = nil
    }

    /// The meeting happening now (or starting within 10 minutes), if any.
    func current() -> CalendarMeeting? {
        guard authorized else { return nil }
        store.refreshSourcesIfNecessary()
        let now = Date()
        return meetings(from: now.addingTimeInterval(-4 * 3600), to: now.addingTimeInterval(10 * 60))
            .filter { $0.end > now }
            .min { abs($0.start.timeIntervalSince(now)) < abs($1.start.timeIntervalSince(now)) }
    }

    /// The next meeting with other people in the coming 12 hours.
    func next() -> CalendarMeeting? {
        guard authorized else { return nil }
        store.refreshSourcesIfNecessary()
        let now = Date()
        return meetings(from: now, to: now.addingTimeInterval(12 * 3600)).first { $0.start > now }
    }

    private func check() {
        store.refreshSourcesIfNecessary()  // pick up accounts added after launch (e.g. Google in Internet Accounts)
        let now = Date()
        for m in meetings(from: now, to: now.addingTimeInterval(Self.leadTime + 60))
        where m.start > now && m.start.timeIntervalSince(now) <= Self.leadTime && !notified.contains(m.id) {
            notified.insert(m.id)
            onUpcoming?(m)
        }
    }

    private func meetings(from: Date, to: Date) -> [CalendarMeeting] {
        let predicate = store.predicateForEvents(withStart: from, end: to, calendars: nil)
        return store.events(matching: predicate).compactMap { event in
            guard !event.isAllDay, event.status != .canceled, let attendees = event.attendees else { return nil }
            if attendees.contains(where: { $0.isCurrentUser && $0.participantStatus == .declined }) { return nil }
            let others = attendees.filter { !$0.isCurrentUser && $0.participantType == .person }
                .map { p -> CalendarMeeting.Person in
                    let email = p.url.absoluteString.lowercased().hasPrefix("mailto:")
                        ? String(p.url.absoluteString.dropFirst(7)) : nil
                    return CalendarMeeting.Person(name: p.name ?? email ?? "?", email: email)
                }
            guard !others.isEmpty else { return nil }
            // recurring events share an identifier: make it unique per occurrence
            let id = "\(event.eventIdentifier ?? event.title ?? "")@\(event.startDate.timeIntervalSince1970)"
            return CalendarMeeting(id: id, title: event.title ?? "Reunião", start: event.startDate,
                                   end: event.endDate, others: others)
        }.sorted { $0.start < $1.start }
    }
}
