import 'package:basalt_mobile/src/inference_settings_screen.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('the settings of a conversation are read as the PC gives them, with where each value comes from', () {
    final v = InferenceView.fromJson({
      'profile': {'id': 'machine-default', 'name': 'Machine Default'},
      'effort': {'saved': 'xhigh', 'used': 'high', 'available': ['none', 'low', 'high']},
      'fields': [
        {'key': 'effort', 'type': 'level', 'value': 'xhigh', 'from': 'profile', 'profile_value': 'xhigh'},
        {'key': 'temperature', 'type': 'number', 'value': 0.2, 'from': 'override', 'profile_value': 0.7, 'min': 0, 'max': 5},
        {'key': 'top_k', 'type': 'integer', 'value': null, 'from': 'cleared', 'profile_value': 40},
      ],
    });
    expect(v.profileName, 'Machine Default');
    expect(v.mapped, isTrue); // xhigh kept, high used
    expect(v.available, ['none', 'low', 'high']);
    expect([for (final f in v.fields) f.changed], [false, true, true]);
    expect(v.fields[1].max, 5);
    expect(v.fields[2].value, isNull);
  });

  test('the thinking level of each function is read with where it comes from', () {
    final v = InferenceView.fromJson({
      'effort': {'saved': 'low', 'used': 'low', 'available': ['low']},
      'fields': [],
      'functions': [
        {'name': 'router', 'key': 'fx_router', 'label': {'it': 'Instradamento della richiesta', 'en': 'Routing a request'}, 'value': 'low', 'from': 'override', 'profile_value': 'none'},
        {'name': 'judge', 'key': 'fx_judge', 'label': {'it': 'Giudice', 'en': 'Judge'}, 'value': null, 'from': 'cleared', 'profile_value': 'none'},
        {'name': 'compaction', 'key': 'fx_compaction', 'label': {'it': 'Compattazione', 'en': 'Compaction'}, 'value': 'none', 'from': 'profile', 'profile_value': 'none'},
      ],
    });
    expect([for (final f in v.functions) f.changed], [true, true, false]);
    expect(v.functions[1].value, isNull);
    expect(v.functions[0].labelIt, 'Instradamento della richiesta');
  });

  test('a level that is used as asked is not shown as mapped', () {
    final v = InferenceView.fromJson({'effort': {'saved': 'low', 'used': 'low', 'available': ['low']}, 'fields': []});
    expect(v.mapped, isFalse);
  });
}
