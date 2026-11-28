import 'package:flutter/material.dart';

import 'api.dart';
import 'i18n.dart';
import 'pc_power.dart';
import 'pc_report_view.dart';
import 'settings.dart';

/// Switches the PC on, to sleep or off through the Raspberry. It asks nothing of the PC first: the PC being off is the case it is for.
class PcPowerScreen extends StatefulWidget {
  const PcPowerScreen({super.key, required this.settings, this.autoWake = false, this.power, this.step = const Duration(seconds: 7)});
  final AppSettings settings;

  /// Starts the wake-up as soon as the page opens (the offer made when the PC does not answer).
  final bool autoWake;

  /// The Raspberry's client; the one for the saved address when null.
  final PcPower? power;

  /// How often the wait looks again.
  final Duration step;

  @override
  State<PcPowerScreen> createState() => _PcPowerScreenState();
}

class _PcPowerScreenState extends State<PcPowerScreen> {
  late final TextEditingController address = TextEditingController(text: widget.settings.pcPowerAddress);
  PcState? state;
  PcReport? report;
  bool loadingReport = false;
  WakePhase? phase;
  bool busy = false;
  bool cancel = false;
  String message = '';
  bool bad = false;

  PcPower get power => widget.power ?? PcPower(address: address.text);

  @override
  void initState() {
    super.initState();
    if (widget.autoWake) {
      _wake();
    } else {
      _refresh();
    }
  }

  @override
  void dispose() {
    cancel = true;
    address.dispose();
    super.dispose();
  }

  /// The state and what the Raspberry knows of the PC: one full status.
  Future<void> _refresh() async {
    setState(() => loadingReport = true);
    final r = await power.report();
    if (!mounted) return;
    setState(() {
      loadingReport = false;
      report = r;
      state = r?.state ?? PcState.unknown;
    });
  }

  /// The button: asks the Raspberry for the full status now.
  Future<void> _askStatus() async {
    setState(() {
      state = null;
      message = '';
      bad = false;
    });
    await _refresh();
  }

  Future<bool> _serverUp() async {
    if (!widget.settings.configured) return true;
    try {
      await Api(widget.settings).hello();
      return true;
    } on ApiError catch (e) {
      return e.status != 0;
    }
  }

  Future<void> _wake() async {
    setState(() {
      busy = true;
      cancel = false;
      message = '';
      bad = false;
    });
    final end = await power.wakeAndWait(
      serverUp: _serverUp,
      step: widget.step,
      cancelled: () => cancel || !mounted,
      onPhase: (p) {
        if (mounted) setState(() => phase = p);
      },
    );
    if (!mounted) return;
    setState(() {
      busy = false;
      bad = end != WakePhase.done && end != WakePhase.cancelled;
      message = Texts.t('pc.end.${end.name}');
    });
    _refresh();
  }

  Future<void> _command(String name) async {
    final sure = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(Texts.t('pc.$name.q')),
        content: Text(Texts.t('pc.$name.warn')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(Texts.t('pc.no'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(Texts.t('pc.$name'))),
        ],
      ),
    );
    if (sure != true) return;
    setState(() {
      busy = true;
      message = '';
      bad = false;
    });
    final r = await (name == 'sleep' ? power.sleep() : power.off());
    if (!mounted) return;
    setState(() {
      busy = false;
      bad = r == null || !r.ok;
      message = r == null ? Texts.t('pc.end.noRaspberry') : (r.ok ? Texts.t('pc.$name.sent') : Texts.t('pc.cmd.failed', [r.detail]));
    });
    await Future<void>.delayed(const Duration(seconds: 6));
    if (mounted) _refresh();
  }

  Future<void> _saveAddress() async {
    if (address.text.trim().isNotEmpty && PcPower.parse(address.text).isEmpty) {
      setState(() {
        message = Texts.t('pc.address.bad');
        bad = true;
      });
      return;
    }
    await widget.settings.setPcPowerAddress(address.text);
    setState(() {
      message = Texts.t('set.saved');
      bad = false;
    });
    _refresh();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final (icon, color, text) = switch (state) {
      PcState.on => (Icons.power_settings_new, Colors.lightGreenAccent, Texts.t('pc.state.on')),
      PcState.off => (Icons.power_off_outlined, Colors.amberAccent, Texts.t('pc.state.off')),
      PcState.unknown => (Icons.portable_wifi_off, Colors.redAccent, Texts.t('pc.state.unknown')),
      null => (Icons.hourglass_empty, Colors.grey, Texts.t('pc.state.checking')),
    };
    return Scaffold(
      appBar: AppBar(title: Text(Texts.t('pc.title'))),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Text(Texts.t('pc.help')),
        const SizedBox(height: 12),
        Card(
          child: ListTile(
            leading: Icon(icon, color: color),
            title: Text(text, key: const ValueKey('pc-state')),
            trailing: IconButton(tooltip: Texts.t('pc.refresh'), onPressed: busy ? null : _refresh, icon: const Icon(Icons.refresh)),
          ),
        ),
        const SizedBox(height: 12),
        if (busy && phase != null && phase != WakePhase.done)
          Card(
            child: ListTile(
              leading: const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2)),
              title: Text(Texts.t('pc.phase.${phase!.name}'), key: const ValueKey('pc-phase')),
              trailing: TextButton(onPressed: () => setState(() => cancel = true), child: Text(Texts.t('pc.cancel'))),
            ),
          ),
        Wrap(spacing: 8, runSpacing: 8, children: [
          OutlinedButton.icon(key: const ValueKey('pc-status'), onPressed: busy || loadingReport ? null : _askStatus, icon: const Icon(Icons.monitor_heart_outlined), label: Text(Texts.t('pc.status'))),
          FilledButton.icon(key: const ValueKey('pc-wake'), onPressed: busy ? null : _wake, icon: const Icon(Icons.power_settings_new), label: Text(Texts.t('pc.wake'))),
          OutlinedButton.icon(key: const ValueKey('pc-sleep'), onPressed: busy ? null : () => _command('sleep'), icon: const Icon(Icons.bedtime_outlined), label: Text(Texts.t('pc.sleep'))),
          OutlinedButton.icon(key: const ValueKey('pc-off'), onPressed: busy ? null : () => _command('off'), icon: const Icon(Icons.power_off_outlined), label: Text(Texts.t('pc.off'))),
        ]),
        if (loadingReport && report == null) const Padding(padding: EdgeInsets.only(top: 16), child: LinearProgressIndicator()),
        if (message.isNotEmpty)
          Padding(padding: const EdgeInsets.only(top: 12), child: Text(message, key: const ValueKey('pc-message'), style: TextStyle(color: bad ? Colors.redAccent : Colors.lightGreenAccent))),
        if (report != null) Padding(padding: const EdgeInsets.only(top: 12), child: PcReportView(report: report!)),
        const Divider(height: 32),
        Text(Texts.t('pc.address.title'), style: theme.textTheme.titleMedium),
        const SizedBox(height: 8),
        TextField(
          controller: address,
          keyboardType: TextInputType.url,
          autocorrect: false,
          onSubmitted: (_) => _saveAddress(),
          decoration: InputDecoration(labelText: Texts.t('pc.address'), hintText: 'raspstart:8787', helperText: Texts.t('pc.address.help'), helperMaxLines: 3, border: const OutlineInputBorder(), prefixIcon: const Icon(Icons.developer_board)),
        ),
        const SizedBox(height: 8),
        Align(alignment: Alignment.centerLeft, child: TextButton(onPressed: _saveAddress, child: Text(Texts.t('set.save')))),
      ]),
    );
  }
}

/// The phone could not reach the PC's server: asks the Raspberry whether the PC is off and, if so, offers to switch it on at once. A PC that is on, or a
/// Raspberry that does not answer, gets a line of explanation instead.
Future<void> offerWake(BuildContext context, AppSettings settings, {PcPower? power}) async {
  final client = power ?? PcPower(address: settings.pcPowerAddress);
  final s = await client.status();
  if (!context.mounted) return;
  final messenger = ScaffoldMessenger.of(context);
  if (s == PcState.unknown) {
    messenger.showSnackBar(SnackBar(content: Text(Texts.t('pc.offer.noraspberry'))));
    return;
  }
  if (s == PcState.on) {
    messenger.showSnackBar(SnackBar(content: Text(Texts.t('pc.offer.on'))));
    return;
  }
  final yes = await showDialog<bool>(
    context: context,
    builder: (_) => AlertDialog(
      title: Text(Texts.t('pc.offer.title')),
      content: Text(Texts.t('pc.offer.body')),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: Text(Texts.t('pc.later'))),
        FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(Texts.t('pc.wake'))),
      ],
    ),
  );
  if (yes == true && context.mounted) {
    await Navigator.of(context).push(MaterialPageRoute(builder: (_) => PcPowerScreen(settings: settings, autoWake: true, power: client)));
  }
}
