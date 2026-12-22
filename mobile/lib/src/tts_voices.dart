import 'package:flutter/services.dart';

/// One voice of the phone's speech engine, as `TtsVoicesChannel.kt` lists it.
class PhoneVoice {
  const PhoneVoice({required this.name, required this.locale, required this.installed, required this.network});
  final String name;
  final String locale;
  final bool installed;

  /// The voice is made on the engine's servers: it needs the network and reads without its data on the phone.
  final bool network;

  String get language => locale.split(RegExp('[-_]')).first.toLowerCase();

  /// How a choice is kept: the name and the locale, which is also what the speech engine is asked for.
  String get id => '$name|$locale';

  /// A voice that can read now: its data is on the phone, or it needs none.
  bool get usable => installed || network;
}

class PhoneVoices {
  const PhoneVoices({required this.engine, required this.voices});
  final String engine;
  final List<PhoneVoice> voices;

  /// The languages the engine has voices for, with how many are on the phone and how many there are.
  Map<String, (int, int)> get languages {
    final out = <String, (int, int)>{};
    for (final v in voices) {
      final (have, all) = out[v.language] ?? (0, 0);
      out[v.language] = (have + (v.installed ? 1 : 0), all + 1);
    }
    return out;
  }

  List<PhoneVoice> of(String language) => [for (final v in voices) if (v.language == language) v]..sort((a, b) => a.name.compareTo(b.name));
}

/// The phone's speech engine, through the Kotlin side. Android does not let an app download or delete a voice's data: that is done on the engine's own screen,
/// which `openInstall` and `openSettings` open.
class TtsVoiceSource {
  TtsVoiceSource({MethodChannel? channel}) : _channel = channel ?? const MethodChannel('app.basalt/tts');
  final MethodChannel _channel;

  Future<PhoneVoices> load() async {
    final r = await _channel.invokeMapMethod<String, Object?>('voices');
    final list = (r?['voices'] as List? ?? const []).whereType<Map>();
    return PhoneVoices(
      engine: '${r?['engine'] ?? ''}',
      voices: [
        for (final v in list)
          PhoneVoice(name: '${v['name']}', locale: '${v['locale']}', installed: v['installed'] != false, network: v['network'] == true),
      ],
    );
  }

  Future<bool> openInstall() async => await _channel.invokeMethod<bool>('install') ?? false;

  Future<bool> openSettings() async => await _channel.invokeMethod<bool>('settings') ?? false;
}

/// What a voice says to be heard, in the language it is for; English when the language is not here.
String previewText(String language) => _samples[language] ?? _samples['en']!;

const _samples = {
  'it': 'Ciao, questa è la mia voce. Posso leggerti le risposte.',
  'en': 'Hello, this is my voice. I can read the answers to you.',
  'fr': 'Bonjour, voici ma voix. Je peux vous lire les réponses.',
  'de': 'Hallo, das ist meine Stimme. Ich kann dir die Antworten vorlesen.',
  'es': 'Hola, esta es mi voz. Puedo leerte las respuestas.',
  'pt': 'Olá, esta é a minha voz. Posso ler as respostas para você.',
  'hu': 'Szia, ez az én hangom. Fel tudom olvasni a válaszokat.',
  'nl': 'Hallo, dit is mijn stem. Ik kan de antwoorden voorlezen.',
  'pl': 'Cześć, to jest mój głos. Mogę czytać Ci odpowiedzi.',
  'ro': 'Bună, aceasta este vocea mea. Pot să îți citesc răspunsurile.',
  'sv': 'Hej, det här är min röst. Jag kan läsa upp svaren för dig.',
  'ru': 'Здравствуйте, это мой голос. Я могу прочитать вам ответы.',
  'tr': 'Merhaba, bu benim sesim. Cevapları sana okuyabilirim.',
  'ja': 'こんにちは、これが私の声です。答えを読み上げます。',
  'zh': '你好，这是我的声音。我可以为你朗读答案。',
  'ko': '안녕하세요, 제 목소리입니다. 답변을 읽어 드릴 수 있습니다.',
  'hi': 'नमस्ते, यह मेरी आवाज़ है। मैं आपको जवाब पढ़कर सुना सकता हूँ।',
  'ar': 'مرحبًا، هذا صوتي. يمكنني قراءة الإجابات لك.',
};

/// The name of a language in the app's language; the code itself when it is not known here.
String languageName(String code, String appLanguage) {
  final row = _names[code];
  if (row == null) return code;
  return appLanguage == 'it' ? row.$1 : row.$2;
}

const _names = {
  'it': ('Italiano', 'Italian'), 'en': ('Inglese', 'English'), 'fr': ('Francese', 'French'), 'de': ('Tedesco', 'German'), 'es': ('Spagnolo', 'Spanish'),
  'pt': ('Portoghese', 'Portuguese'), 'hu': ('Ungherese', 'Hungarian'), 'nl': ('Olandese', 'Dutch'), 'pl': ('Polacco', 'Polish'), 'ro': ('Rumeno', 'Romanian'),
  'sv': ('Svedese', 'Swedish'), 'ru': ('Russo', 'Russian'), 'tr': ('Turco', 'Turkish'), 'ja': ('Giapponese', 'Japanese'), 'zh': ('Cinese', 'Chinese'),
  'ko': ('Coreano', 'Korean'), 'hi': ('Hindi', 'Hindi'), 'ar': ('Arabo', 'Arabic'), 'el': ('Greco', 'Greek'), 'cs': ('Ceco', 'Czech'), 'da': ('Danese', 'Danish'),
  'fi': ('Finlandese', 'Finnish'), 'no': ('Norvegese', 'Norwegian'), 'nb': ('Norvegese', 'Norwegian'), 'uk': ('Ucraino', 'Ukrainian'), 'bg': ('Bulgaro', 'Bulgarian'),
  'hr': ('Croato', 'Croatian'), 'sk': ('Slovacco', 'Slovak'), 'sl': ('Sloveno', 'Slovenian'), 'sr': ('Serbo', 'Serbian'), 'he': ('Ebraico', 'Hebrew'),
  'id': ('Indonesiano', 'Indonesian'), 'th': ('Thai', 'Thai'), 'vi': ('Vietnamita', 'Vietnamese'), 'ca': ('Catalano', 'Catalan'),
};
