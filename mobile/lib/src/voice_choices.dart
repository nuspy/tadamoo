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
      Padding(padding: const EdgeInsets.only(top: 4, bottom: 12), child: Text(Texts.t('set.stt.help'), style: theme.textTheme.bodySmall)),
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
