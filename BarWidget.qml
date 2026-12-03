import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "kewk.omaleap"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property string cliBin: Qt.resolvedUrl("bin/omaleap").toString().replace(/^file:\/\//, "")

  property bool popupOpen: false
  property bool setupComplete: true
  property bool linkPaused: false
  property bool clipboardSync: true
  property string linkMode: "lan"
  property bool tailscaleInstalled: false
  property bool tailscaleConnected: false
  property var linkedClients: []
  property var nearbyPeers: []
  property bool scanning: false
  property bool pairingBusy: false
  property string pairingCode: ""
  property string pairingTarget: ""
  property bool pairingConfirmed: false
  property string feedbackText: ""

  readonly property var edgeOrder: ["right", "left", "top", "bottom"]

  function close() {
    popupOpen = false
  }

  function plainSafe(s) {
    return String(s || "").replace(/[<>]/g, "").slice(0, 120)
  }

  function refreshStatus() {
    if (!statusProc.running) {
      statusProc.running = true
    }
  }

  function scanNearby() {
    if (!discoverProc.running) {
      scanning = true
      discoverProc.running = true
    }
  }

  function runAction(args) {
    if (actionProc.running) return
    actionProc.command = [root.cliBin].concat(args)
    actionProc.running = true
  }

  function nextEdge(current) {
    var idx = edgeOrder.indexOf(current)
    return edgeOrder[(idx + 1) % edgeOrder.length]
  }

  function pairPeer(peer) {
    if (pairingBusy || pairProc.running) return
    var target = peer.lan_ip || peer.tailscale_ip || peer.hostname
    if (!target) return
    pairingBusy = true
    pairingCode = ""
    pairingConfirmed = false
    pairingTarget = root.plainSafe(peer.hostname || target)
    feedbackText = ""
    pairProc.command = [root.cliBin, "pair", String(target), "--edge", "right", "--json"]
    pairProc.running = true
  }

  function confirmPairingCode() {
    if (!pairProc.running || pairingConfirmed || pairingCode.length === 0) return
    pairingConfirmed = true
    // The CLI saves trust only after reading this exact line (see confirm_code_locally).
    pairProc.write("confirm " + pairingCode + "\n")
  }

  Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  Component.onCompleted: refreshStatus()

  Process {
    id: statusProc
    command: [root.cliBin, "status", "--json"]
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          var d = JSON.parse(this.text)
          root.setupComplete = d.setup_complete !== false
          root.linkPaused = Boolean(d.paused)
          root.clipboardSync = d.clipboard !== false
          root.linkMode = String(d.mode || "lan")
          root.tailscaleInstalled = Boolean(d.tailscale && d.tailscale.installed)
          root.tailscaleConnected = Boolean(d.tailscale && d.tailscale.connected)
          root.linkedClients = Array.isArray(d.clients) ? d.clients : []
        } catch (e) {}
      }
    }
  }

  Process {
    id: discoverProc
    command: [root.cliBin, "discover", "--timeout", "1.0", "--json"]
    stdout: StdioCollector {
      onStreamFinished: {
        root.scanning = false
        try {
          var d = JSON.parse(this.text)
          root.nearbyPeers = Array.isArray(d.peers) ? d.peers : []
        } catch (e) {
          root.nearbyPeers = []
        }
      }
    }
    onExited: root.scanning = false
  }

  Process {
    id: actionProc
    stdout: StdioCollector {
      onStreamFinished: root.refreshStatus()
    }
    onExited: root.refreshStatus()
  }

  Process {
    id: pairProc
    stdinEnabled: true
    stderr: SplitParser {
      onRead: function(line) {
        var m = /^PAIR_CODE\s+([0-9]{3}-[0-9]{3})$/.exec(String(line || "").trim())
        if (m) {
          root.pairingCode = m[1]
        }
      }
    }
    stdout: StdioCollector {
      onStreamFinished: {
        root.pairingBusy = false
        root.pairingCode = ""
        root.pairingTarget = ""
        root.pairingConfirmed = false
        try {
          var d = JSON.parse(this.text)
          if (d.status === "linked" && d.client) {
            var base = strings.t("msg.linked")
              .arg(root.plainSafe(d.client.hostname))
              .arg(root.plainSafe(d.client.edge))
            if (d.security_prompt === "tailscale_restrict") {
              root.feedbackText = base + " " + strings.t("security.tailscalePrompt")
            } else if (d.security_prompt === "tailscale_install") {
              root.feedbackText = base + " " + strings.t("security.installPrompt")
            } else {
              root.feedbackText = base
            }
          } else if (d.status === "plugin_missing") {
            root.feedbackText = strings.t("msg.pluginMissing").arg(root.plainSafe(d.target))
          } else if (d.status === "cancelled") {
            root.feedbackText = strings.t("msg.cancelled").arg(root.plainSafe(d.target))
          } else if (d.status === "declined") {
            root.feedbackText = strings.t("msg.declined").arg(root.plainSafe(d.target))
          } else if (d.message) {
            root.feedbackText = root.plainSafe(d.message)
          }
        } catch (e) {}
        root.refreshStatus()
        root.scanNearby()
      }
    }
    onExited: {
      root.pairingBusy = false
      root.pairingCode = ""
      root.pairingTarget = ""
      root.pairingConfirmed = false
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.linkPaused ? "󰌺" : "󰍺"
    active: root.setupComplete && root.linkedClients.length > 0 && !root.linkPaused
    tooltipText: !root.setupComplete
      ? strings.t("tooltip.setup")
      : (root.linkedClients.length === 0
        ? strings.t("tooltip.idle")
        : (root.linkPaused
          ? strings.t("tooltip.paused")
          : strings.t("tooltip.active").arg(Commons.I18n.formatNumber(root.linkedClients.length))))
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.runAction(["toggle", "--json"])
      } else {
        root.popupOpen = !root.popupOpen
        if (root.popupOpen) {
          root.refreshStatus()
          if (root.setupComplete) {
            root.scanNearby()
          }
        }
      }
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(320))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(8)

      RowLayout {
        width: parent.width
        spacing: Style.space(8)

        Text {
          textFormat: Text.PlainText
          text: strings.t("title")
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
          Layout.fillWidth: true
        }

        Text {
          textFormat: Text.PlainText
          text: !root.setupComplete
            ? strings.t("status.setup")
            : (root.linkPaused ? strings.t("status.paused") : strings.t("status.active"))
          color: Qt.alpha(Commons.Color.popups.text, 0.65)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        ToggleSwitch {
          visible: root.setupComplete
          checked: !root.linkPaused
          onToggled: root.runAction([root.linkPaused ? "resume" : "pause", "--json"])
        }
      }

      Button {
        visible: !root.setupComplete
        width: parent.width
        text: strings.t("action.setup")
        onClicked: root.bar.run("xdg-terminal-exec '" + root.cliBin + "' setup")
      }

      PanelSeparator { width: parent.width }

      Text {
        textFormat: Text.PlainText
        text: strings.t("section.linked")
        color: Qt.alpha(Commons.Color.popups.text, 0.65)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: true
      }

      Text {
        visible: root.linkedClients.length === 0
        textFormat: Text.PlainText
        text: strings.t("empty.linked")
        color: Qt.alpha(Commons.Color.popups.text, 0.65)
        font.family: Style.font.family
        font.pixelSize: Style.font.body
      }

      Repeater {
        model: root.linkedClients
        delegate: RowLayout {
          width: column.width
          spacing: Style.space(6)

          Text {
            textFormat: Text.PlainText
            text: root.plainSafe(modelData.hostname)
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.body
            elide: Text.ElideRight
            Layout.fillWidth: true
          }

          Button {
            text: strings.t("action.sendUrl")
            onClicked: root.runAction(["open", "--to", String(modelData.hostname), "--notify", "--json"])
          }

          Button {
            text: root.plainSafe(modelData.edge)
            onClicked: root.runAction(["edge", String(modelData.id), root.nextEdge(modelData.edge), "--json"])
          }

          Button {
            text: strings.t("action.unpair")
            onClicked: root.runAction(["unpair", String(modelData.id), "--json"])
          }
        }
      }

      PanelSeparator { width: parent.width }

      RowLayout {
        width: parent.width
        spacing: Style.space(6)

        Text {
          textFormat: Text.PlainText
          text: strings.t("section.nearby")
          color: Qt.alpha(Commons.Color.popups.text, 0.65)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          font.bold: true
          Layout.fillWidth: true
        }

        Button {
          text: root.scanning ? strings.t("action.scanning") : strings.t("action.scan")
          onClicked: root.scanNearby()
        }
      }

      Text {
        visible: !root.scanning && root.nearbyPeers.length === 0
        textFormat: Text.PlainText
        text: strings.t("empty.nearby")
        color: Qt.alpha(Commons.Color.popups.text, 0.65)
        font.family: Style.font.family
        font.pixelSize: Style.font.body
        wrapMode: Text.WordWrap
        width: parent.width
      }

      Repeater {
        model: root.nearbyPeers
        delegate: RowLayout {
          width: column.width
          spacing: Style.space(6)

          Text {
            textFormat: Text.PlainText
            text: root.plainSafe(modelData.hostname)
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.body
            elide: Text.ElideRight
            Layout.fillWidth: true
          }

          Text {
            visible: modelData.linked || !modelData.has_plugin
            textFormat: Text.PlainText
            text: modelData.linked ? strings.t("badge.linked") : strings.t("badge.needsPlugin")
            color: Qt.alpha(Commons.Color.popups.text, 0.65)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }

          Button {
            visible: !modelData.linked && modelData.has_plugin
            text: root.pairingBusy ? strings.t("action.linking") : strings.t("action.link")
            onClicked: root.pairPeer(modelData)
          }
        }
      }

      RowLayout {
        visible: root.pairingBusy && root.pairingCode.length > 0
        width: parent.width
        spacing: Style.space(6)

        Text {
          textFormat: Text.PlainText
          text: root.pairingConfirmed
            ? strings.t("msg.waitingPeer").arg(root.pairingTarget).arg(root.pairingCode)
            : strings.t("msg.verifyCode").arg(root.pairingTarget).arg(root.pairingCode)
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          font.bold: true
          wrapMode: Text.WordWrap
          Layout.fillWidth: true
        }

        Button {
          visible: !root.pairingConfirmed
          text: strings.t("action.codesMatch")
          onClicked: root.confirmPairingCode()
        }

        Button {
          text: strings.t("action.cancel")
          onClicked: pairProc.running = false
        }
      }

      Text {
        visible: root.feedbackText.length > 0
        textFormat: Text.PlainText
        text: root.feedbackText
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
        width: parent.width
      }

      PanelSeparator { width: parent.width }

      Text {
        textFormat: Text.PlainText
        text: strings.t("section.security")
        color: Qt.alpha(Commons.Color.popups.text, 0.65)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: true
      }

      RowLayout {
        width: parent.width
        spacing: Style.space(8)

        Column {
          Layout.fillWidth: true
          spacing: Style.space(2)

          Text {
            textFormat: Text.PlainText
            text: strings.t("security.clipboard")
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.body
          }

          Text {
            textFormat: Text.PlainText
            text: strings.t("security.clipboardHint")
            color: Qt.alpha(Commons.Color.popups.text, 0.65)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }
        }

        ToggleSwitch {
          checked: root.clipboardSync
          onToggled: root.runAction(["clipboard", root.clipboardSync ? "off" : "on", "--json"])
        }
      }

      RowLayout {
        visible: root.tailscaleInstalled && root.tailscaleConnected
        width: parent.width
        spacing: Style.space(8)

        Column {
          Layout.fillWidth: true
          spacing: Style.space(2)

          Text {
            textFormat: Text.PlainText
            text: strings.t("security.tailscaleOnly")
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.body
          }

          Text {
            textFormat: Text.PlainText
            text: strings.t("security.tailscaleHint")
            color: Qt.alpha(Commons.Color.popups.text, 0.65)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }
        }

        ToggleSwitch {
          checked: root.linkMode === "tailscale-only"
          onToggled: root.runAction(["mode", root.linkMode === "tailscale-only" ? "lan" : "tailscale-only", "--json"])
        }
      }

      RowLayout {
        width: parent.width
        spacing: Style.space(6)

        Button {
          visible: !root.tailscaleInstalled || !root.tailscaleConnected
          text: strings.t("security.setupTailscale")
          Layout.fillWidth: true
          onClicked: root.bar.run("xdg-terminal-exec '" + root.cliBin + "' setup-tailscale --tailscale-only")
        }

        Button {
          text: strings.t("action.restart")
          onClicked: root.runAction(["restart", "--json"])
        }
      }
    }
  }
}
