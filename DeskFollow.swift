import Foundation

struct Seat: Hashable {
    let id: String
    let slot: Int
    let role: String
}

struct DeskStep: Hashable, Decodable {
    let id, role: String
    let slot: Int
    let start: Double
    var seat: Seat { Seat(id:id,slot:slot,role:role) }
    var valid: Bool {
        id.utf8.count == 32 && id.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
            && (0...128).contains(slot) && (1..<150).contains(role.count) && start.isFinite && start > 0
    }
}

/// Only explicit departures count. A change of project, a pause, or a programmatic
/// close must not train this preference. Roles can move slots between steps.
final class DeskFollow {
    private struct Departure: Codable {
        let id, role: String
        let start: Double
        let count: Int
        func matches(_ step: DeskStep) -> Bool { id == step.id && role == step.role }
    }
    private let defaults: UserDefaults
    private let key = "deskDepartures.v1"
    private var departures: [Departure]
    private(set) var displayed: [Seat:DeskStep] = [:]
    private var seen: Set<DeskStep> = []

    init(_ defaults: UserDefaults = .standard) {
        self.defaults = defaults
        departures = defaults.data(forKey:key).flatMap {
            try? JSONDecoder().decode([Departure].self,from:$0)
        } ?? []
    }

    func update(_ steps: [DeskStep], allowed: Bool, pinned: Set<Seat>) -> (close:[Seat],open:[Seat]) {
        let live = Set(steps.filter { $0.valid })
        let closed = displayed.compactMap { !live.contains($0.value) || pinned.contains($0.key) ? $0.key : nil }
        for seat in closed { displayed.removeValue(forKey:seat) }
        seen.formIntersection(live)
        var open: [Seat] = []
        for step in steps where live.contains(step) && !seen.contains(step) {
            seen.insert(step)
            guard allowed, !pinned.contains(step.seat), displayed[step.seat] == nil else { continue }
            if let last = departures.first(where: { $0.matches(step) }),
               last.count >= 2 || last.start == step.start { continue }
            displayed[step.seat] = step
            open.append(step.seat)
        }
        // A fast handoff may reuse the same window before the next web tick.
        // Keep it alive so the old close callback cannot detach the new step.
        let reused = Set(closed).intersection(open)
        return (closed.filter { !reused.contains($0) },open.filter { !reused.contains($0) })
    }

    func detach(_ seat: Seat) { displayed.removeValue(forKey:seat) }

    // One return to the office can hide several previews. Only the front
    // employee was dismissed, and an ambiguous order must cost nobody a turn.
    func leave(front:Seat?) -> [Seat] {
        let closed=Array(displayed.keys)
        if let front { dismiss(front) }
        displayed.removeAll()
        return closed
    }

    @discardableResult
    func dismiss(_ seat: Seat) -> Bool {
        guard let step = displayed.removeValue(forKey:seat) else { return false }
        let count = (departures.first { $0.matches(step) }?.count ?? 0) + 1
        departures.removeAll { $0.matches(step) }
        departures.append(Departure(id:step.id,role:step.role,start:step.start,count:count))
        if departures.count > 128 { departures.removeFirst(departures.count - 128) }
        if let data = try? JSONEncoder().encode(departures) { defaults.set(data,forKey:key) }
        return true
    }
}
