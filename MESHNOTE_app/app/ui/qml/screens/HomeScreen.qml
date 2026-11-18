import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "../components"

// Basic mode: drop zone, progress, results. Nothing to choose, start or save.
Item {
    id: home
    signal pickFolder()
    signal pickBlender()
    readonly property bool hasResults: app.results.length > 0

    readonly property bool inventoryOnly: app.detailMode && app.options.analyze_only

    function statusColor(s) { return s === "ok" ? Theme.c.ok : (s === "partial" ? Theme.c.warn : (s === "cancelled" ? Theme.c.ink3 : Theme.c.danger)) }

    Flickable {
        anchors.fill: parent
        contentHeight: col.implicitHeight + 64
        clip: true
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        ColumnLayout {
            id: col
            width: Math.min(parent.width - 80, 1000)
            x: (parent.width - width) / 2
            y: (home.hasResults || app.busy) ? 24 : Math.max(24, (home.height - implicitHeight) / 2 - 30)
            spacing: 0

            // ---------------------------------------------------- drop zone (or progress while running)
            Rectangle {
                id: zone
                Layout.fillWidth: true
                Layout.preferredHeight: app.busy ? 168 : (home.hasResults ? 132 : 300)
                radius: 16
                color: dz.containsDrag ? Theme.alpha(Theme.c.accent, 0.07) : Theme.c.surface
                Canvas {
                    anchors.fill: parent
                    visible: !app.busy
                    property string col: dz.containsDrag ? Theme.css(Theme.c.accent, 1) : Theme.css(Theme.c.ink, 0.16)
                    onColChanged: requestPaint()
                    onWidthChanged: requestPaint(); onHeightChanged: requestPaint()
                    onPaint: {
                        var c = getContext("2d"); c.reset();
                        c.strokeStyle = col; c.lineWidth = dz.containsDrag ? 2 : 1.2; c.setLineDash([6, 6]);
                        var r = 16, w = width - 2, h = height - 2;
                        c.beginPath(); c.moveTo(1 + r, 1); c.lineTo(w - r, 1); c.arcTo(w, 1, w, 1 + r, r);
                        c.lineTo(w, h - r); c.arcTo(w, h, w - r, h, r); c.lineTo(1 + r, h); c.arcTo(1, h, 1, h - r, r);
                        c.lineTo(1, 1 + r); c.arcTo(1, 1, 1 + r, 1, r); c.closePath(); c.stroke();
                    }
                }
                DropArea {
                    id: dz
                    anchors.fill: parent
                    onDropped: (d) => {
                        if (!d.hasUrls || !d.urls.length) return
                        var a = []; for (var i = 0; i < d.urls.length; i++) a.push(d.urls[i].toString())
                        app.openPaths(a)
                    }
                }

                ColumnLayout {
                    visible: !app.busy
                    anchors.centerIn: parent
                    spacing: home.hasResults ? 6 : 12
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: dz.containsDrag ? (home.inventoryOnly ? "ドロップしてメッシュ一覧を取得" : "ドロップすると全モデルを解析して保存します")
                              : (home.hasResults ? "次の作品をドロップ" : "作品フォルダ・ZIP・unitypackage・モデルファイルをドロップ")
                        font.pixelSize: home.hasResults ? 18 : 24; font.weight: Font.Medium; color: Theme.c.ink
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: home.inventoryOnly ? "メッシュ一覧を取得したあと、カスタマイズで出力するパーツを選べます" : "含まれる全モデルを解析し、トポロジー・UV・ボーン構造（＋シェイプキー・アニメーション名）のPNGを transparent／white フォルダに自動保存します"
                        font.pixelSize: 13; color: Theme.c.ink3
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "フォルダを選ぶ"
                        font.pixelSize: 12; color: Theme.c.accent; font.underline: pickMa.containsMouse
                        visible: app.blender.state === "ok"
                        MouseArea { id: pickMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: home.pickFolder() }
                        Accessible.role: Accessible.Link; Accessible.name: text
                    }
                }

                // progress
                ColumnLayout {
                    visible: app.busy
                    anchors.fill: parent; anchors.margins: 28
                    spacing: 10
                    RowLayout {
                        Layout.fillWidth: true
                        Spinner { size: 18 }
                        Text {
                            text: app.progress.modelsTotal > 0
                                  ? ("モデル " + (app.progress.modelIndex + 1) + " / " + app.progress.modelsTotal + "　" + app.progress.stageLabel)
                                  : (app.progress.stageLabel || "")
                            font.pixelSize: 18; font.weight: Font.Medium; color: Theme.c.ink
                        }
                        Item { Layout.fillWidth: true }
                        MnButton { kind: "ghost"; compact: true; text: "中止"; onClicked: app.cancel() }
                    }
                    Text {
                        Layout.fillWidth: true; elide: Text.ElideMiddle
                        text: (app.progress.inputsTotal > 1 ? ("入力 " + (app.progress.inputIndex + 1) + " / " + app.progress.inputsTotal + "　") : "")
                              + app.progress.inputName + (app.progress.modelName ? "  ›  " + app.progress.modelName : "")
                        font.pixelSize: 13; color: Theme.c.ink2
                    }
                    ProgressBar {
                        Layout.fillWidth: true
                        from: 0; to: Math.max(1, app.progress.modelsTotal)
                        value: app.progress.modelIndex + ({"load": 0.1, "analyze": 0.35, "render": 0.6, "compose": 0.8, "save": 0.95}[app.progress.stage] || 0)
                    }
                    Text { text: app.progress.inventoryOnly ? "パーツ選択用のメッシュ一覧を取得しています。" : "完成したモデルの画像はその場で保存されます。中止しても保存済みの画像は残ります。"; font.pixelSize: 12; color: Theme.c.ink3 }
                }
            }

            // ---------------------------------------------------- engine status / one-time setup
            Item {
                Layout.fillWidth: true
                Layout.topMargin: 12
                implicitHeight: app.blender.state === "ok" || app.blender.state === "checking" ? 22 : warn.implicitHeight
                RowLayout {
                    visible: app.blender.state === "ok" || app.blender.state === "checking"
                    spacing: 8
                    Rectangle { width: 8; height: 8; radius: 4; color: Theme.c.ok; visible: app.blender.state === "ok" }
                    Spinner { size: 14; visible: app.blender.state === "checking" }
                    Text {
                        text: app.blender.state === "ok" ? ("解析エンジン Blender " + app.blender.version) : "解析エンジンを確認しています…"
                        font.pixelSize: 12; color: Theme.c.ink3
                    }
                    Text { text: "·"; color: Theme.c.ink3; visible: app.blender.state === "ok" && !home.hasResults && !app.busy }
                    Text {
                        visible: app.blender.state === "ok" && !home.hasResults && !app.busy
                        text: "サンプルで試す"
                        font.pixelSize: 12; color: Theme.c.accent; font.underline: sampleMa.containsMouse
                        MouseArea { id: sampleMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: app.trySample() }
                    }
                }
                Panel {
                    id: warn
                    visible: app.blender.state === "missing" || app.blender.state === "old"
                    width: parent.width
                    implicitHeight: wcol.implicitHeight + 40
                    border.color: Theme.alpha(Theme.c.warn, 0.45)
                    ColumnLayout {
                        id: wcol
                        anchors.fill: parent; anchors.margins: 20
                        spacing: 8
                        Text { text: "最初に一度だけ、解析エンジンの準備が必要です"; font.pixelSize: 16; font.weight: Font.DemiBold; color: Theme.c.ink }
                        Text {
                            text: app.setup.state === "running" ? app.setup.message
                                : "MESHNOTE は Blender を裏側で使って解析します。このPCに Blender 4.2 以降が見つかりませんでした。\n「準備する」を押すと、Blender 公式サイトから Blender " + app.setup.version + " LTS（約400MB）をダウンロードし、公式の SHA-256 と照合してから MESHNOTE 専用フォルダに展開します。以後はドロップだけで動きます（モデルは送信しません）。"
                            font.pixelSize: 13; color: Theme.c.ink2; wrapMode: Text.WordWrap; Layout.fillWidth: true; lineHeight: 1.3
                        }
                        ProgressBar { visible: app.setup.state === "running"; Layout.fillWidth: true; from: 0; to: 1; value: app.setup.progress }
                        Text { visible: app.setup.state === "error"; text: app.setup.message; color: Theme.c.danger; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        RowLayout {
                            spacing: 10; Layout.topMargin: 4
                            MnButton { kind: "primary"; compact: true; text: app.setup.state === "running" ? "準備しています…" : "準備する（同意して開始）"; enabled: app.setup.state !== "running"; onClicked: app.startEngineSetup() }
                            MnButton { kind: "secondary"; compact: true; text: "blender.exe を指定"; onClicked: home.pickBlender() }
                            MnButton { kind: "ghost"; compact: true; text: "中止"; visible: app.setup.state === "running"; onClicked: app.cancelEngineSetup() }
                        }
                    }
                }
            }

            // ---------------------------------------------------- batch summary
            RowLayout {
                visible: home.hasResults && !app.busy
                Layout.topMargin: 28; Layout.bottomMargin: 12
                spacing: 18
                Text { text: "結果"; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.c.ink }
                Repeater {
                    model: [["ok", "成功"], ["partial", "一部成功"], ["failed", "失敗"]]
                    delegate: Row {
                        required property var modelData
                        spacing: 6
                        visible: (app.counts[modelData[0]] || 0) > 0 || modelData[0] === "ok"
                        Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: home.statusColor(modelData[0]) }
                        Text { text: modelData[1] + " " + (app.counts[modelData[0]] || 0); font.pixelSize: 13; color: Theme.c.ink2 }
                    }
                }
            }

            RowLayout {
                visible: !app.busy && app.results.some(r => r.models.some(m => m.thumbs.length > 0))
                Layout.bottomMargin: 10
                spacing: 8
                Text { text: "プレビュー表示"; font.pixelSize: 12; color: Theme.c.ink3 }
                MnSegmented {
                    options: [{value: "white", label: "白背景"}, {value: "transparent", label: "透明"}]
                    value: app.previewBg
                    onPicked: (v) => app.setPreviewBg(v)
                }
                Text { text: "どちらも保存済みです（表示の切り替えのみ）"; font.pixelSize: 12; color: Theme.c.ink3 }
            }

            MnButton { visible: app.partModels.length > 0 && !app.detailMode && !app.busy; text: "パーツ別出力"; onClicked: app.setDetailMode(true) }
            Text {
                visible: app.partResults.length > 0
                text: "パーツ別出力 · 成功 " + app.partResults.filter(r => !!r.folder).length + " 件"
                color: Theme.c.ink
            }
            Repeater {
                model: app.partResults
                RowLayout {
                    required property var modelData
                    Image { source: modelData.preview; Layout.preferredWidth: 80; Layout.preferredHeight: 80; sourceSize.width: 160; fillMode: Image.PreserveAspectFit }
                    Text { text: "パーツ · " + modelData.name + " " + modelData.error; color: Theme.c.ink; Layout.fillWidth: true; wrapMode: Text.Wrap }
                    MnButton { visible: !!modelData.folder; text: "保存先を開く"; onClicked: app.openFolder(modelData.folder) }
                }
            }
            Repeater {
                model: app.busy ? [] : app.results
                delegate: Panel {
                    id: res
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.bottomMargin: 14
                    implicitHeight: rcol.implicitHeight + 40
                    ColumnLayout {
                        id: rcol
                        anchors.fill: parent; anchors.margins: 20
                        spacing: 10
                        RowLayout {
                            Layout.fillWidth: true
                            Rectangle { width: 8; height: 8; radius: 4; color: home.statusColor(res.modelData.status) }
                            Text {
                                text: res.modelData.name + "　" + res.modelData.statusLabel
                                font.pixelSize: 17; font.weight: Font.Medium; color: Theme.c.ink
                                Layout.fillWidth: true; elide: Text.ElideRight
                            }
                            MnButton { kind: "primary"; compact: true; text: "出力フォルダを開く"; visible: res.modelData.outDir !== ""; onClicked: app.openFolder(res.modelData.outDir) }
                        }
                        Text { visible: res.modelData.error !== ""; text: res.modelData.error; font.pixelSize: 13; color: Theme.c.danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        Text {
                            visible: res.modelData.outDir !== ""
                            text: res.modelData.outDir + (res.modelData.location === "sibling" ? "　（MESHNOTE.exe の場所に書き込めないため、入力の隣に保存しました）"
                                  : res.modelData.location === "fallback" ? "　（MESHNOTE.exe の場所にも入力の隣にも書き込めないため、ピクチャに保存しました）" : "")
                            font.pixelSize: 12; color: Theme.c.ink3; Layout.fillWidth: true; elide: Text.ElideMiddle
                        }
                        Repeater {
                            model: res.modelData.models
                            delegate: ColumnLayout {
                                id: md
                                required property var modelData
                                Layout.fillWidth: true
                                Layout.topMargin: 6
                                spacing: 6
                                RowLayout {
                                    Layout.fillWidth: true
                                    Rectangle { width: 6; height: 6; radius: 3; color: home.statusColor(md.modelData.status) }
                                    Text { text: md.modelData.rel; font.pixelSize: 13; color: Theme.c.ink; Layout.fillWidth: true; elide: Text.ElideMiddle }
                                    Text {
                                        text: md.modelData.statusLabel + (md.modelData.files ? "　" + md.modelData.files + "枚" : "")
                                        font.pixelSize: 12; color: Theme.c.ink3
                                    }
                                    Text {
                                        visible: md.modelData.folder !== ""
                                        text: "開く"; font.pixelSize: 12; color: Theme.c.accent; font.underline: om.containsMouse
                                        MouseArea { id: om; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: app.openFolder(md.modelData.folder) }
                                    }
                                }
                                Text { visible: md.modelData.error !== ""; text: md.modelData.error; font.pixelSize: 12; color: Theme.c.danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                Text { visible: (md.modelData.info || "") !== ""; text: md.modelData.info || ""; font.pixelSize: 12; color: Theme.c.ink3; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 10
                                    visible: md.modelData.thumbs.length > 0
                                    Repeater {
                                        model: md.modelData.thumbs
                                        delegate: Rectangle {
                                            required property var modelData
                                            width: 170; height: 170
                                            color: Theme.c.surface2; border.color: Theme.c.line
                                            Image {
                                                anchors.fill: parent; anchors.margins: 1
                                                source: app.previewBg === "transparent" && modelData.transparent ? modelData.transparent : modelData.white
                                                fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
                                            }
                                            ToolTip.visible: tma.containsMouse; ToolTip.text: modelData.name + "（透明・白背景の両方を保存済み）"
                                            MouseArea { id: tma; anchors.fill: parent; hoverEnabled: true }
                                        }
                                    }
                                }
                            }
                        }
                        Text {
                            visible: res.modelData.skipped > 0
                            text: "対象外 " + res.modelData.skipped + " 件（理由は analysis.log）"
                            font.pixelSize: 12; color: Theme.c.ink3
                            ToolTip.visible: skm.containsMouse; ToolTip.text: res.modelData.skippedList.join("\n")
                            MouseArea { id: skm; anchors.fill: parent; hoverEnabled: true }
                        }
                    }
                }
            }

            Text {
                Layout.topMargin: 28
                text: "MESHNOTE.exe（またはショートカット）にフォルダ・ZIP・unitypackageをドロップしても同じように動きます。すべてこのPCの中で処理され、モデルや画像が送信されることはありません。"
                font.pixelSize: 12; color: Theme.c.ink3; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
        }
    }
}
