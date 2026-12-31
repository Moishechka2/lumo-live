// Only modifier transitions and an anonymous count of ordinary keystrokes.
// Never record key codes for typed text or intercept system shortcuts.
struct DoubleCommand {
    private var press: (Double, UInt32, UInt16)?
    private var last: (Double, UInt32, UInt16)?

    mutating func reset() { press = nil; last = nil }

    mutating func change(code: UInt16, down: Bool, otherModifier: Bool,
                         keyCount: UInt32, time: Double) -> Bool {
        guard (code == 54 || code == 55), !otherModifier else { reset(); return false }
        if down {
            if press != nil { reset(); return false }
            press = (time, keyCount, code)
            return false
        }
        guard let (start, count, key) = press, time >= start, time - start <= 0.36,
              keyCount == count, key == code else { reset(); return false }
        press = nil
        if let (prior, previousCount, previousKey) = last,
           previousKey == code, start >= prior, start - prior <= 0.39,
           time - prior <= 0.54, previousCount == keyCount {
            reset()
            return true
        }
        last = (time, keyCount, code)
        return false
    }
}
