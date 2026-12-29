import SwiftUI

struct ShareView: View {
    let sender: String
    let count: Int

    var body: some View {
        VStack(spacing: 8) {
            Text("Sync complete")
            Text("\(sender) shared \(count) items")
            Text("100% offline")
        }
    }
}
