import Foundation
import FreefallClient
import FreefallCore
import SwiftUI

/// The next task and Pause stay visible above the scrolling task details.
struct QueueHeader: View {
    @ObservedObject var state: AppState
    let queue: QueueUpdated
    let generation: UUID

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text(queue.paused ? "Queue paused" : "Up next").font(T.label)
                Text("\(queue.items.count)").font(T.mono).foregroundStyle(P.ink2)
                Spacer()
                Button(queue.paused ? "Resume" : "Pause") {
                    state.changeQueue(queue, generation: generation) { session in
                        if queue.paused { return state.queueAvailable && session.resumeQueue(queue) }
                        session.pauseQueue()
                        return true
                    }
                }
                .buttonStyle(LinkButton(color: P.canopy))
                .disabled(queue.paused && (!state.queueAvailable || !queue.canStart(in: state.effectiveMode)))
                .help(queue.paused ? "Run waiting requests in order" : "Finish the current task, then wait")
            }
            if let first = queue.items.first {
                Text(verbatim: first.text).font(T.body).lineLimit(2).truncationMode(.tail)
                if !queue.canStart(in: state.effectiveMode) {
                    Text("Restore the original \(first.mode) settings, move the request or cancel it.")
                        .font(T.caption).foregroundStyle(P.ink2)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct QueueList: View {
    @ObservedObject var state: AppState
    let queue: QueueUpdated
    let generation: UUID
    @ViewState private var reviewingID: Int?

    var body: some View {
        if let reviewingID, let item = queue.items.first(where: { $0.id == reviewingID }) {
            HStack {
                Button("Back to queue") { self.reviewingID = nil }.buttonStyle(LinkButton())
                Spacer()
                Text(verbatim: item.mode).font(T.caption).foregroundStyle(P.ink2)
            }
            ScrollView {
                Text(verbatim: item.text).font(T.body).foregroundStyle(P.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .textSelection(.enabled)
            }
            .frame(height: 96).focusable().accessibilityLabel("Full request")
        } else {
            List {
                ForEach(queue.items) { item in
                    row(item).listRowInsets(EdgeInsets()).listRowSeparator(.hidden)
                }
                .onMove { offsets, destination in
                    guard offsets.count == 1, let from = offsets.first, queue.items.indices.contains(from) else { return }
                    move(queue.items[from], to: destination > from ? destination - 1 : destination)
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .environment(\.defaultMinListRowHeight, 30)
            .frame(height: CGFloat(min(4, queue.items.count)) * 32)
            .accessibilityLabel("Waiting requests")
        }
    }

    private func row(_ item: QueueUpdated.Item) -> some View {
        let index = queue.items.firstIndex(of: item) ?? 0
        return HStack(spacing: 4) {
            Image(systemName: "line.3.horizontal").foregroundStyle(P.ink3).accessibilityHidden(true)
            Button { reviewingID = item.id } label: {
                Text(verbatim: item.text).font(T.body).foregroundStyle(P.ink).lineLimit(1)
                    .frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .help("Read the full request")
            .accessibilityLabel("Review request \(index + 1) of \(queue.items.count), \(String(item.text.prefix(80)))")
            .accessibilityHint("Opens the full request without starting it")
            Button { move(item, to: index - 1) } label: {
                Image(systemName: "chevron.up").frame(width: 24, height: 24)
            }
            .disabled(index == 0).accessibilityLabel("Move request \(index + 1) up").help("Move up")
            Button { move(item, to: index + 1) } label: {
                Image(systemName: "chevron.down").frame(width: 24, height: 24)
            }
            .disabled(index + 1 == queue.items.count).accessibilityLabel("Move request \(index + 1) down").help("Move down")
            Button {
                state.changeQueue(queue, generation: generation) { $0.cancelQueued(item.id, in: queue) }
            } label: { Image(systemName: "xmark.circle").frame(width: 24, height: 24) }
            .accessibilityLabel("Cancel request \(index + 1)").help("Cancel waiting request")
        }
        .buttonStyle(.borderless)
        .frame(height: 30)
    }

    private func move(_ item: QueueUpdated.Item, to index: Int) {
        guard let ids = queue.moving(item.id, to: index) else { return }
        state.changeQueue(queue, generation: generation) { $0.reorderQueue(ids, in: queue) }
    }
}
