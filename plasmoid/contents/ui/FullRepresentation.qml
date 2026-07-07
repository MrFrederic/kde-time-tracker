import QtQuick
import QtQuick.Layouts
import org.kde.plasma.components as PC3
import org.kde.plasma.extras as PlasmaExtras
import org.kde.kirigami as Kirigami

PlasmaExtras.Representation {
    id: full

    Layout.preferredWidth: Kirigami.Units.gridUnit * 24
    Layout.preferredHeight: Kirigami.Units.gridUnit * 20
    collapseMarginsHint: true

    property bool showHistory: false

    header: PlasmaExtras.PlasmoidHeading {
        RowLayout {
            anchors.fill: parent
            Kirigami.Heading {
                Layout.leftMargin: Kirigami.Units.smallSpacing
                level: 4
                text: full.showHistory ? "History" : "Today"
            }
            Item { Layout.fillWidth: true }
            PC3.ToolButton {
                icon.name: "view-history"
                checkable: true
                checked: full.showHistory
                onClicked: full.showHistory = checked
                PC3.ToolTip.text: "Show history"
                PC3.ToolTip.visible: hovered
            }
        }
    }

    contentItem: StackLayout {
        currentIndex: full.showHistory ? 1 : 0

        // --- page 0: today's jobs ---
        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            PC3.ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true

                ListView {
                    id: jobList
                    clip: true
                    spacing: Kirigami.Units.smallSpacing
                    model: root.ts.jobs

                    delegate: Item {
                        required property var modelData
                        readonly property string jobName: modelData.name
                        readonly property bool recording: root.ts.active === jobName
                        property bool renaming: false
                        property bool confirmingDelete: false

                        width: jobList.width
                        height: row.implicitHeight

                        Timer {
                            running: parent.confirmingDelete
                            interval: 3000
                            onTriggered: parent.confirmingDelete = false
                        }

                        RowLayout {
                            id: row
                            anchors.left: parent.left
                            anchors.right: parent.right
                            spacing: Kirigami.Units.smallSpacing

                            PC3.ToolButton {
                                icon.name: recording ? "media-playback-stop" : "media-playback-start"
                                onClicked: root.call(recording ? "StopJob" : "StartJob",
                                                     recording ? [] : [jobName])
                                PC3.ToolTip.text: recording ? "Stop recording" : "Start recording"
                                PC3.ToolTip.visible: hovered
                            }

                            PC3.Label {
                                visible: !renaming
                                Layout.fillWidth: true
                                text: jobName
                                elide: Text.ElideRight
                                font.bold: recording
                                opacity: recording && root.ts.paused ? 0.6 : 1
                            }

                            PC3.TextField {
                                visible: renaming
                                Layout.fillWidth: true
                                onVisibleChanged: if (visible) { text = jobName; forceActiveFocus(); }
                                onAccepted: { root.call("RenameJob", [jobName, text]); renaming = false; }
                                Keys.onEscapePressed: renaming = false
                            }

                            PC3.Label {
                                text: root.fmt(modelData.seconds)
                                font.features: { "tnum": 1 }
                            }

                            Repeater {
                                model: ["-15", "-1", "+1", "+15"]
                                PC3.ToolButton {
                                    required property string modelData
                                    text: modelData
                                    onClicked: root.call("AdjustJob", [jobName, modelData])
                                }
                            }

                            PC3.ToolButton {
                                icon.name: "edit-rename"
                                onClicked: renaming = !renaming
                                PC3.ToolTip.text: "Rename"
                                PC3.ToolTip.visible: hovered
                            }

                            PC3.ToolButton {
                                icon.name: confirmingDelete ? "emblem-warning" : "edit-delete"
                                onClicked: {
                                    if (confirmingDelete) {
                                        root.call("RemoveJob", [jobName]);
                                    } else {
                                        confirmingDelete = true;
                                    }
                                }
                                PC3.ToolTip.text: confirmingDelete ? "Click again to delete" : "Delete"
                                PC3.ToolTip.visible: hovered
                            }
                        }
                    }

                    PlasmaExtras.PlaceholderMessage {
                        anchors.centerIn: parent
                        width: parent.width - Kirigami.Units.gridUnit * 4
                        visible: jobList.count === 0
                        iconName: root.daemonUp ? "chronometer" : "dialog-error"
                        text: root.daemonUp ? "No jobs yet" : "Backend not running"
                        explanation: root.daemonUp ? "Add one below to start tracking."
                                                   : "Run kde-time-tracker-daemon or re-run install.sh."
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                PC3.TextField {
                    id: newJob
                    Layout.fillWidth: true
                    enabled: root.daemonUp
                    placeholderText: "New job name…"
                    onAccepted: { root.call("AddJob", [text]); text = ""; }
                }
                PC3.ToolButton {
                    icon.name: "list-add"
                    enabled: root.daemonUp && newJob.text.trim() !== ""
                    onClicked: { root.call("AddJob", [newJob.text]); newJob.text = ""; }
                }
            }
        }

        // --- page 1: history ---
        PC3.ScrollView {
            ListView {
                id: historyList
                clip: true
                spacing: Kirigami.Units.largeSpacing
                model: root.ts.history

                delegate: ColumnLayout {
                    required property var modelData
                    width: historyList.width
                    spacing: 0

                    RowLayout {
                        Layout.fillWidth: true
                        Kirigami.Heading { level: 5; text: modelData.day }
                        Item { Layout.fillWidth: true }
                        PC3.Label {
                            text: root.fmt(modelData.total)
                            font.bold: true
                            font.features: { "tnum": 1 }
                        }
                    }

                    Repeater {
                        model: modelData.jobs
                        RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.leftMargin: Kirigami.Units.gridUnit
                            PC3.Label {
                                Layout.fillWidth: true
                                text: modelData.name
                                elide: Text.ElideRight
                            }
                            PC3.Label {
                                text: root.fmt(modelData.seconds)
                                font.features: { "tnum": 1 }
                            }
                        }
                    }
                }

                PlasmaExtras.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - Kirigami.Units.gridUnit * 4
                    visible: historyList.count === 0
                    iconName: "view-history"
                    text: "No history yet"
                    explanation: "Finished days appear here after the 04:00 reset."
                }
            }
        }
    }
}
