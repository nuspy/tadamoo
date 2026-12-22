import 'package:flutter/material.dart';

import 'i18n.dart';
import 'settings.dart';
import 'voice.dart';

/// The two choices of this phone's voice that belong to the phone and not to the PC: which recognizer writes what is said, and which of the phone's voices reads
/// the answers. Each phone keeps its own; with no choice made, the recognizer follows what the PC says for phones and the reading uses the phone's default voice.
class VoiceChoices extends StatefulWidget {
  const VoiceChoices({super.key, required this.settings, required this.voice});
  final AppSettings settings;
  final Voice voice;

  @override
  State<VoiceChoices> createState() => _VoiceChoicesState();
}

class _VoiceChoicesState extends State<VoiceChoices> {
  late Future<List<Map<String, String>>> voices = widget.voice.voices();
  bool? nano;                                   // whether the speech model is on this phone (null while it is asked)
  String? nanoProblem;

  @override
  void initState() {
    super.initState();
    _nanoLook();
  }

  Future<void> _nanoLook() async {
    final have = await widget.voice.nanoInstalled();
    if (mounted) setState(() => nano = have);
  }

  Future<void> _nanoInstall() async {
    setState(() => nanoProblem = null);
    final why = await widget.voice.installNano();
    if (mounted) setState(() => nanoProblem = why);
    await _nanoLook();
  }

  Future<void> _nanoRemove() async {
    await widget.voice.removeNano();
    await _nanoLook();
  }

  Widget _nanoRow(ThemeData theme) {
    final mb = (Voice.nanoSize / 1e6).round();
    return ListenableBuilder(
      listenable: widget.voice,
      builder: (context, _) {
        final progress = widget.voice.modelProgress;
        final Widget state;
        if (progress != null) {
          state = Row(children: [
            Expanded(child: LinearProgressIndicator(key: const ValueKey('nano-progress'), value: progress)),
            const SizedBox(width: 12),
            Text(Texts.t('set.nano.progress', [(progress * 100).floor()]), style: theme.textTheme.bodySmall),
            TextButton(style: TextButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: widget.voice.cancelNano, child: Text(Texts.t('set.nano.cancel'))),
          ]);
        } else if (nano == true) {
          state = Row(children: [
            Expanded(child: Text(Texts.t('set.nano.ready', [mb]), key: const ValueKey('nano-state'))),
            TextButton(key: const ValueKey('nano-remove'), style: TextButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: _nanoRemove, child: Text(Texts.t('set.nano.remove'))),
          ]);
        } else {
          state = Row(children: [
            Expanded(child: Text(Texts.t('set.nano.missing', [mb]), key: const ValueKey('nano-state'))),
            FilledButton(key: const ValueKey('nano-install'), style: FilledButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: nano == null ? null : _nanoInstall, child: Text(Texts.t('set.nano.install'))),
          ]);
        }
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(Texts.t('set.nano.title'), style: theme.textTheme.titleSmall),
          state,
          if (nanoProblem != null) Padding(padding: const EdgeInsets.only(top: 4), child: Text(nanoProblem!, key: const ValueKey('nano-problem'), style: TextStyle(color: theme.colorScheme.error))),
        ]);
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final s = widget.settings;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SizedBox(height: 12),
      DropdownButtonFormField<String>(
        key: const ValueKey('stt-choice'),
        initialValue: s.sttEngine,
        isExpanded: true,
        decoration: InputDecoration(labelText: Texts.t('set.stt'), border: const OutlineInputBorder()),
        items: [
          DropdownMenuItem(value: '', child: Text(Texts.t('set.stt.pc'))),
          DropdownMenuItem(value: 'cohere', child: Text(Texts.t('set.stt.cohere'))),
          DropdownMenuItem(value: 'system', child: Text(Texts.t('set.stt.system'))),
        ],
        onChanged: (v) => s.setSttEngine(v ?? '').then((_) => setState(() {})),
      ),
      Padding(padding: const EdgeInsets.only(top: 4, bottom: 8), child: Text(Texts.t('set.stt.help'), style: theme.textTheme.bodySmall)),
      _nanoRow(theme),
      const SizedBox(height: 16),
      FutureBuilder<List<Map<String, String>>>(
        future: voices,
        builder: (context, snap) {
          final list = snap.data ?? const <Map<String, String>>[];
          final values = {for (final v in list) '${v['name']}|${v['locale']}': '${v['name']}'};
          final current = values.containsKey(s.ttsVoice) ? s.ttsVoice : '';
          return DropdownButtonFormField<String>(
            key: const ValueKey('tts-choice'),
            initialValue: current,
            isExpanded: true,
            decoration: InputDecoration(labelText: Texts.t('set.tts'), border: const OutlineInputBorder(), helperText: Texts.t('set.tts.help'), helperMaxLines: 3),
            items: [
              DropdownMenuItem(value: '', child: Text(Texts.t('set.tts.default'))),
              for (final e in values.entries) DropdownMenuItem(value: e.key, child: Text(e.value, overflow: TextOverflow.ellipsis)),
            ],
            onChanged: (v) => s.setTtsVoice(v ?? '').then((_) => setState(() {})),
          );
        },
      ),
    ]);
  }
}
