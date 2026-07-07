import QtQuick
import org.kde.plasma.plasmoid
import org.kde.plasma.components as PC3
import org.kde.kirigami as Kirigami
import org.kde.plasma.workspace.dbus as DBus

PlasmoidItem {
    id: root

    readonly property string service: "org.mrfrederic.TimeTracker"
    readonly property bool daemonUp: watcher.registered
    // full daemon state; the plasmoid renders this and nothing else
    property var ts: ({ active: "", paused: false, warning: false, jobs: [], history: [] })

    function call(member, args) {
        const reply = DBus.SessionBus.asyncCall({
            service: root.service, path: "/", iface: root.service,
            member: member, arguments: args || []
        });
        reply.finished.connect(() => {
            if (reply.isValid && reply.value) {
                root.ts = JSON.parse(reply.value);
            }
        });
    }

    function fmt(sec) {
        const m = Math.floor(sec / 60);
        return Math.floor(m / 60) + ":" + String(m % 60).padStart(2, "0");
    }

    function fmt5(sec) {
        const m = Math.round(sec / 300) * 5;
        return Math.floor(m / 60) + ":" + String(m % 60).padStart(2, "0");
    }

    function activeSeconds() {
        const j = root.ts.jobs.find(j => j.name === root.ts.active);
        return j ? j.seconds : 0;
    }

    DBus.DBusServiceWatcher {
        id: watcher
        busType: DBus.BusType.Session
        watchedService: root.service
    }

    Timer {
        running: root.daemonUp
        repeat: true
        triggeredOnStart: true
        // tick every second when it matters, lazily when idle and collapsed
        interval: (root.ts.active || root.expanded) ? 1000 : 10000
        onTriggered: root.call("GetState")
    }
    onExpandedChanged: if (expanded && daemonUp) call("GetState")

    Plasmoid.icon: "chronometer"
    toolTipMainText: "Time Tracker"
    toolTipSubText: !daemonUp ? "Backend not running"
        : ts.active ? ts.active + " — " + fmt(activeSeconds()) + (ts.paused ? " (paused)" : "")
        : "No job recording"

    compactRepresentation: MouseArea {
        onClicked: {
            if (root.ts.warning) {
                root.call("DismissWarning");
            } else {
                root.expanded = !root.expanded;
            }
        }

        Kirigami.Icon {
            anchors.fill: parent
            source: "chronometer"
            visible: !root.ts.active
            // dim when the backend is missing
            opacity: root.daemonUp ? 1 : 0.5
        }

        PC3.Label {
            anchors.fill: parent
            visible: !!root.ts.active
            text: root.fmt5(root.activeSeconds())
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            fontSizeMode: Text.Fit
            minimumPixelSize: 8
            font.bold: true
            font.features: { "tnum": 1 }
            color: root.ts.warning ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
            opacity: root.ts.paused ? 0.6 : 1
        }
    }

    fullRepresentation: FullRepresentation {}
}
