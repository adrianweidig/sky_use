import CoreGraphics

/// A single status or confirmation pill for the display nearest the target.
/// Coordinates are Quartz points with y increasing downwards. Pass the body
/// and visible frame in the same space, either global or panel-local.
enum PillPlacement {
    /// One display: its whole bounds, and the part without the menu bar
    /// (and the notch strip) and the Dock.
    struct Screen: Equatable {
        var bounds: CGRect
        var visible: CGRect

        /// The overlay covers the entire display. Only its pill is inset.
        var localVisible: CGRect {
            let frame = visible.intersection(bounds)
            let usable = frame.isEmpty || frame.isNull ? bounds : frame
            return usable.offsetBy(dx: -bounds.minX, dy: -bounds.minY)
        }
    }

    /// The user can hide the buddy without losing an approval request.
    static func visible(buddy: Bool, requesting: Bool, selected: Bool) -> Bool {
        selected && (buddy || requesting)
    }

    /// Points kept between the pill and the edge of the visible frame.
    static let margin: CGFloat = 8
    /// Pill centre below the body centre (the old fixed offset).
    static let drop: CGFloat = Theme.Buddy.pillGap + 15
    /// Allow a two-line confirmation with stacked controls on narrower screens.
    static func width(in visible: CGRect) -> CGFloat {
        min(560, max(1, visible.width - 2 * margin))
    }

    /// `NSScreen.visibleFrame` (AppKit, bottom-left origin) in Quartz points.
    /// `primaryHeight` is the height of the primary screen (`NSScreen.screens[0]`).
    static func quartz(appKit r: CGRect, primaryHeight: CGFloat) -> CGRect {
        CGRect(x: r.minX, y: primaryHeight - r.maxY, width: r.width, height: r.height)
    }

    /// The one screen that shows the pill: the screen the buddy's tip is on
    /// (edges count; where two touch the first listed wins), else the
    /// nearest. Without it a tip near a boundary drew the pill on two screens.
    static func owner(tip: CGPoint, screens: [Screen]) -> Int? {
        guard tip.x.isFinite, tip.y.isFinite else { return nil }
        if let i = screens.firstIndex(where: { s in
            s.bounds.minX <= tip.x && tip.x <= s.bounds.maxX && s.bounds.minY <= tip.y && tip.y <= s.bounds.maxY
        }) { return i }
        func distance(_ r: CGRect) -> CGFloat {
            let dx = max(r.minX - tip.x, 0, tip.x - r.maxX), dy = max(r.minY - tip.y, 0, tip.y - r.maxY)
            return dx * dx + dy * dy
        }
        return screens.indices.min { distance(screens[$0].bounds) < distance(screens[$1].bounds) }
    }

    /// Pill centre for a buddy body centre `c`: centred under the body; above
    /// it when there is no room below; then moved the least to lie inside
    /// `visible` less `margin`. A pill wider than the screen keeps its right
    /// end, where Cancel and Now are.
    static func center(body c: CGPoint, size: CGSize, visible v: CGRect) -> CGPoint {
        guard v.width > 2 * margin, v.height > 2 * margin else { return CGPoint(x: v.midX, y: v.midY) }
        let area = v.insetBy(dx: margin, dy: margin)
        let hw = size.width / 2, hh = size.height / 2
        let x = size.width >= area.width ? area.maxX - hw : min(max(c.x, area.minX + hw), area.maxX - hw)
        // A two-line summary can put controls below the text. Keep the same
        // gap from the buddy as for a 34-point single-line confirmation.
        let offset = drop + max(0, hh - 17)
        var y = c.y + offset
        if y + hh > area.maxY { y = c.y - offset }
        y = size.height >= area.height ? area.minY + hh : min(max(y, area.minY + hh), area.maxY - hh)
        return CGPoint(x: x, y: y)
    }
}
