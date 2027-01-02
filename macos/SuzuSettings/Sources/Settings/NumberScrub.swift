import AppKit
import SwiftUI

/// 盖在数字框上：按住上下拖改数字，按住 ⇧ 每次变 10 倍。单击、双击和横着划选仍交给下面的输入框
struct NumberScrub: NSViewRepresentable {
    let range: ClosedRange<Double>
    let step: Double
    var editing = false
    /// 开始拖，返回此时的数值
    let begin: () -> Double
    let change: (Double) -> Void
    @Environment(\.isEnabled) private var enabled

    func makeNSView(context: Context) -> ScrubView { ScrubView() }
    func updateNSView(_ view: ScrubView, context: Context) {
        if view.spec?.editing != editing || view.enabled != enabled { view.window?.invalidateCursorRects(for: view) }
        view.spec = self
        view.enabled = enabled
    }

    /// 往上拖 up 点后的连续数值（不取整），用于增量累加，途中按松 ⇧ 不跳变
    static func advance(_ current: Double, up: Double, fast: Bool, range: ClosedRange<Double>, step: Double) -> Double {
        let perPoint = max(step / 2, (range.upperBound - range.lowerBound) / 600) * (fast ? 10 : 1)
        return (current + up * perPoint).clamped(to: range)
    }

    /// 按步长取整并夹紧到区间内
    static func snap(_ raw: Double, range: ClosedRange<Double>, step: Double) -> Double {
        let clamped = raw.clamped(to: range)
        guard step > 0 else { return clamped }
        return (range.lowerBound + ((clamped - range.lowerBound) / step).rounded() * step).clamped(to: range)
    }

    /// 往上拖 up 点后的数值，按步长取整
    static func value(from base: Double, up: Double, fast: Bool, range: ClosedRange<Double>, step: Double) -> Double {
        snap(advance(base, up: up, fast: fast, range: range, step: step), range: range, step: step)
    }

    final class ScrubView: NSView {
        var spec: NumberScrub?
        var enabled = true
        private var press: NSEvent?
        private var cursorPushed = false
        /// 正在拖：按下时的设置、连续累加值、上次给出的数值。整段用按下时的那份设置，单位中途变了也不跳
        private var drag: (spec: NumberScrub, raw: Double, last: Double)?

        override func hitTest(_ point: NSPoint) -> NSView? { enabled ? super.hitTest(point) : nil }
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { false }
        override func resetCursorRects() {
            if enabled { addCursorRect(bounds, cursor: spec?.editing == true ? .iBeam : .resizeUpDown) }
        }
        override func viewWillMove(toWindow newWindow: NSWindow?) {
            if newWindow == nil { endDrag() }
            super.viewWillMove(toWindow: newWindow)
        }

        override func mouseDown(with event: NSEvent) { press = event }

        override func rightMouseDown(with event: NSEvent) {
            guard let field = field(in: window?.contentView) else { super.rightMouseDown(with: event); return }
            if field.currentEditor() == nil { window?.makeFirstResponder(field) }
            if let editor = field.currentEditor() as? NSTextView { editor.rightMouseDown(with: event) } else { field.rightMouseDown(with: event) }
        }

        override func mouseDragged(with event: NSEvent) {
            if var d = drag {
                d.raw = NumberScrub.advance(d.raw, up: -event.deltaY, fast: event.modifierFlags.contains(.shift), range: d.spec.range, step: d.spec.step)
                let next = NumberScrub.snap(d.raw, range: d.spec.range, step: d.spec.step)
                if next != d.last { d.spec.change(next) }
                d.last = next
                drag = d
                return
            }
            guard let press, let spec else { return }
            let dx = event.locationInWindow.x - press.locationInWindow.x, dy = event.locationInWindow.y - press.locationInWindow.y
            guard max(abs(dx), abs(dy)) >= 3 else { return }
            if abs(dy) >= abs(dx) {
                let base = spec.begin()
                drag = (spec, base, base)
                if !cursorPushed { NSCursor.resizeUpDown.push(); cursorPushed = true }
            } else {
                self.press = nil
                forward(press)   // 横着划选
            }
        }

        override func mouseUp(with event: NSEvent) {
            let wasDragging = drag != nil
            let pressed = press
            endDrag()
            guard !wasDragging, let pressed else { return }
            window?.postEvent(event, atStart: true)   // 输入框按下后要等到这个松开
            forward(pressed)
        }

        private func endDrag() {
            (press, drag) = (nil, nil)
            if cursorPushed { NSCursor.pop(); cursorPushed = false }
        }

        private func forward(_ event: NSEvent) {
            guard let field = field(in: window?.contentView) else { return }
            if let editor = field.currentEditor() as? NSTextView { editor.mouseDown(with: event) } else { field.mouseDown(with: event) }
        }
        /// 盖着的那个输入框
        private func field(in view: NSView?) -> NSTextField? {
            guard let view, !view.isHidden else { return nil }
            if let f = view as? NSTextField, f.isEditable, f.convert(f.bounds, to: nil).intersects(convert(bounds, to: nil).insetBy(dx: 1, dy: 4)) { return f }
            return view.subviews.lazy.compactMap { self.field(in: $0) }.first
        }
    }
}
