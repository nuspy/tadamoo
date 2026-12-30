import 'dart:async';

import 'package:flutter/material.dart';

import 'api.dart';
import 'i18n.dart';

/// One load profile as the PC lists it (`GET /api/profiles`): its name, the model it loads, a one-line summary, and the values the load takes.
class LoadProfile {
  LoadProfile(this.name, this.model, this.summary, this.values, this.hasVoice, this.modelMissing, this.isDefault);
  final String name;
  final String model;
  final String summary;
  final Map<String, dynamic> values;
  final bool hasVoice;
  final bool modelMissing;
  final bool isDefault;

  /// The load profiles of the answer; those without a model (the built-in safe one keeps the model in use) stay in the list too.
  static List<LoadProfile> from(Map<String, dynamic> answer) {
    final out = <LoadProfile>[];
    for (final p in (answer['load'] as List?) ?? const []) {
      if (p is! Map) continue;
      final s = (p['summary'] as Map?) ?? const {};
      out.add(LoadProfile(
        '${p['name']}',
        '${p['model'] ?? ''}',
        '${s['text'] ?? ''}',
        Map<String, dynamic>.from((p['values'] as Map?) ?? const {}),
        p['voice'] is Map,
        s['model_missing'] == true,
        p['default'] == true,
      ));
    }
    return out;
  }

  /// The model's file name without folders and extension.
  String get modelName {
    if (model.isEmpty) return '';
    final file = model.split(RegExp(r'[\\/]')).last;
    return file.toLowerCase().endsWith('.basalt') ? file.substring(0, file.length - 7) : file;
  }
}

/// Chooses which load profile the PC loads, from the phone: the profiles the PC keeps (Models > Loader), the model that is in use now, and a button that
/// asks the PC to load the chosen one. The PC does the work; the page waits for it to answer again, since a different model starts the server again.
class ModelProfileScreen extends StatefulWidget {
  const ModelProfileScreen({super.key, required this.api, this.step = const Duration(seconds: 3), this.waitFor = const Duration(minutes: 30)});
  final Api api;

  /// How often the wait looks at the PC, and how long it waits at most.
  final Duration step;
  final Duration waitFor;

  @override
  State<ModelProfileScreen> createState() => _ModelProfileScreenState();
}

class _ModelProfileScreenState extends State<ModelProfileScreen> {
  List<LoadProfile> profiles = [];
  String? chosen;
  String inUse = '';
  bool loadedNow = false;
  bool loadingNow = false;
  bool reading = true;
  bool busy = false;
  bool cancel = false;
  String message = '';
  bool bad = false;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  @override
  void dispose() {
    cancel = true;
    super.dispose();
  }

  /// The model in use and the profiles, read again.
  Future<void> _refresh() async {
    setState(() => reading = true);
    try {
      await _readHealth();
      final list = LoadProfile.from(await widget.api.get('/api/profiles'));
      if (!mounted) return;
      setState(() {
        profiles = list;
        if (chosen == null || !list.any((p) => p.name == chosen)) {
          final d = list.where((p) => p.isDefault);
          chosen = list.isEmpty ? null : (d.isNotEmpty ? d.first.name : list.first.name);
        }
        if (message.isNotEmpty && bad) message = '';
      });
    } on ApiError catch (e) {
      if (mounted) setState(() { message = Texts.t('mp.err.read', [e.message]); bad = true; });
    }
    if (mounted) setState(() => reading = false);
  }

  Future<void> _readHealth() async {
    final h = await widget.api.get('/health');
    if (!mounted) return;
    setState(() {
      inUse = '${h['model'] ?? ''}';
      loadedNow = h['loaded'] == true;
      loadingNow = h['loading'] == true;
    });
  }

  LoadProfile? get _chosen {
    for (final p in profiles) {
      if (p.name == chosen) return p;
    }
    return null;
  }

  Future<bool> _confirm(LoadProfile p) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(Texts.t('mp.confirm.title', [p.name])),
        content: Text(Texts.t('mp.confirm.body')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: Text(Texts.t('mp.cancel'))),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(Texts.t('mp.load'))),
        ],
      ),
    );
    return ok == true;
  }

  /// Writes the profile's voice functions (when it has any), asks the PC to load the profile's values and model, and waits for it.
  Future<void> _load() async {
    final p = _chosen;
    if (p == null || busy) return;
    if (!await _confirm(p) || !mounted) return;
    setState(() { busy = true; message = Texts.t('mp.asking', [p.name]); bad = false; });
    try {
      if (p.hasVoice) await widget.api.post('/api/profiles', {'action': 'use', 'name': p.name});
      final r = await widget.api.post('/api/loader/load', {'values': p.values, if (p.model.isNotEmpty) 'model': p.model});
      final notes = [for (final n in (r['notes'] as List?) ?? const []) '$n'];
      if (r['status'] == 'saved' && notes.contains('model_on_restart')) {
        if (mounted) setState(() { message = Texts.t('mp.onrestart', [p.name]); bad = false; });
      } else {
        await _wait(p);
      }
    } on ApiError catch (e) {
      if (mounted) setState(() { message = Texts.t('mp.err.load', [e.message]); bad = true; });
    }
    if (mounted) setState(() => busy = false);
    if (mounted && !bad) _refresh();
  }

  /// Looks at the PC until the profile's model is loaded; the PC does not answer for a moment when a different model starts the server again.
  Future<void> _wait(LoadProfile p) async {
    final end = DateTime.now().add(widget.waitFor);
    var seen = false;
    while (!cancel && DateTime.now().isBefore(end)) {
      await Future<void>.delayed(widget.step);
      if (cancel || !mounted) return;
      try {
        await _readHealth();
        seen = true;
        final same = p.model.isEmpty || inUse.isEmpty || p.modelName.toLowerCase().contains(inUse.toLowerCase()) || inUse.toLowerCase().contains(p.modelName.toLowerCase());
        if (loadedNow && !loadingNow && same) {
          setState(() { message = Texts.t('mp.done', [p.name]); bad = false; });
          return;
        }
        setState(() { message = Texts.t('mp.waiting', [p.name]); bad = false; });
      } on ApiError {
        if (mounted) setState(() { message = Texts.t(seen ? 'mp.restarting' : 'mp.waiting', [p.name]); bad = false; });
      }
    }
    if (mounted && !cancel) setState(() { message = Texts.t('mp.late', [p.name]); bad = true; });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final p = _chosen;
    return Scaffold(
      appBar: AppBar(title: Text(Texts.t('mp.title')), actions: [IconButton(tooltip: Texts.t('mp.refresh'), onPressed: busy ? null : _refresh, icon: const Icon(Icons.refresh))]),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Card(
          child: ListTile(
            key: const ValueKey('mp-now'),
            leading: Icon(loadedNow ? Icons.memory : (loadingNow ? Icons.hourglass_top : Icons.power_off_outlined)),
            title: Text(Texts.t('mp.now')),
            subtitle: Text(inUse.isEmpty ? Texts.t('mp.none') : '$inUse${loadingNow ? ' · ${Texts.t('mp.loading')}' : (loadedNow ? '' : ' · ${Texts.t('mp.notloaded')}')}'),
          ),
        ),
        const SizedBox(height: 16),
        if (reading && profiles.isEmpty) const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator())),
        if (profiles.isNotEmpty) ...[
          Text(Texts.t('mp.pick'), style: theme.textTheme.titleMedium),
          const SizedBox(height: 8),
          RadioGroup<String>(
            groupValue: chosen,
            onChanged: (v) { if (!busy) setState(() => chosen = v); },
            child: Column(children: [
              for (final x in profiles)
                RadioListTile<String>(
                  key: ValueKey('mp-${x.name}'),
                  contentPadding: EdgeInsets.zero,
                  value: x.name,
                  title: Text(x.name),
                  subtitle: Text([if (x.modelName.isNotEmpty) x.modelName, if (x.summary.isNotEmpty) x.summary, if (x.modelMissing) Texts.t('mp.missing')].join('\n')),
                  isThreeLine: x.modelName.isNotEmpty && x.summary.isNotEmpty,
                ),
            ]),
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            key: const ValueKey('mp-load'),
            onPressed: (busy || p == null || p.modelMissing) ? null : _load,
            icon: busy ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.play_arrow),
            label: Text(Texts.t('mp.load')),
          ),
        ],
        if (!reading && profiles.isEmpty && !bad) Padding(padding: const EdgeInsets.all(8), child: Text(Texts.t('mp.empty'))),
        if (message.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: Text(message, key: const ValueKey('mp-message'), style: TextStyle(color: bad ? Colors.redAccent : Colors.lightGreenAccent))),
      ]),
    );
  }
}
