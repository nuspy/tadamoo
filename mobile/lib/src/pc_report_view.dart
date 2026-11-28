import 'package:flutter/material.dart';

import 'i18n.dart';
import 'pc_power.dart';

/// What the Raspberry knows of the PC and of itself, as the lines of a card. A value the Raspberry cannot read is said so, never left blank.
class PcReportView extends StatelessWidget {
  const PcReportView({super.key, required this.report});
  final PcReport report;

  static Map<String, dynamic> _map(Object? v) => v is Map ? Map<String, dynamic>.from(v) : <String, dynamic>{};
  static List<Map<String, dynamic>> _list(Object? v) => v is List ? [for (final e in v) if (e is Map) Map<String, dynamic>.from(e)] : const [];

  static String num1(Object? v, [String unit = '']) => v is num ? '${v == v.roundToDouble() ? v.toInt() : v.toStringAsFixed(1)}$unit' : Texts.t('pc.na');
  static String gb(Object? mb) => mb is num ? (mb / 1024).toStringAsFixed(1) : Texts.t('pc.na');

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final pc = report.pc;
    final cpu = _map(pc['cpu']);
    final ram = _map(pc['ram']);
    final rasp = report.raspberry;
    final raspRam = _map(rasp['ram']);
    final card = _map(rasp['scheda']);
    final wifi = _map(rasp['wifi']);
    final power = _map(rasp['alimentazione']);
    final children = <Widget>[];

    Widget title(String key) => Padding(padding: const EdgeInsets.only(top: 14, bottom: 4), child: Text(Texts.t(key), style: theme.textTheme.titleSmall));
    Widget row(String label, String value) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 2),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(flex: 4, child: Text(label, style: theme.textTheme.bodyMedium?.copyWith(color: theme.colorScheme.onSurfaceVariant))),
            Expanded(flex: 6, child: Text(value, textAlign: TextAlign.end)),
          ]),
        );

    if (report.error.isNotEmpty) {
      children.add(Text(Texts.t('pc.rep.error', [report.error]), style: const TextStyle(color: Colors.amberAccent)));
    } else if (report.state != PcState.on) {
      children.add(Text(Texts.t('pc.rep.off')));
    } else {
      children.addAll([
        row(Texts.t('pc.rep.name'), '${pc['nome'] ?? Texts.t('pc.na')}'),
        row(Texts.t('pc.rep.up'), num1(pc['acceso_da_ore'], ' h')),
        title('pc.rep.cpu'),
        row(Texts.t('pc.rep.model'), '${cpu['nome'] ?? Texts.t('pc.na')}'),
        row(Texts.t('pc.rep.use'), num1(cpu['uso_percento'], ' %')),
        row(Texts.t('pc.rep.freq'), num1(cpu['frequenza_mhz'], ' MHz')),
        row(Texts.t('pc.rep.cores'), '${cpu['core'] ?? Texts.t('pc.na')} / ${cpu['thread'] ?? Texts.t('pc.na')}'),
        row(Texts.t('pc.rep.temp'), cpu['temperatura_c'] == null ? Texts.t('pc.na') : num1(cpu['temperatura_c'], ' °C')),
        title('pc.rep.ram'),
        row(Texts.t('pc.rep.used'), '${num1(ram['usata_gb'])} / ${num1(ram['totale_gb'], ' GB')} (${num1(ram['uso_percento'], ' %')})'),
        row(Texts.t('pc.rep.free'), num1(ram['libera_gb'], ' GB')),
      ]);
      for (final g in _list(pc['gpu'])) {
        final free = g['vram_totale_mb'] is num && g['vram_usata_mb'] is num ? (g['vram_totale_mb'] as num) - (g['vram_usata_mb'] as num) : null;
        children.addAll([
          title('pc.rep.gpu'),
          Text('${g['nome'] ?? ''}', key: const ValueKey('pc-gpu-name')),
          row(Texts.t('pc.rep.use'), num1(g['uso_percento'], ' %')),
          row(Texts.t('pc.rep.vram'), '${gb(g['vram_usata_mb'])} / ${gb(g['vram_totale_mb'])} GB'),
          row(Texts.t('pc.rep.vramfree'), '${gb(free)} GB'),
          row(Texts.t('pc.rep.temp'), num1(g['temperatura_c'], ' °C')),
          row(Texts.t('pc.rep.fan'), num1(g['ventola_percento'], ' %')),
          row(Texts.t('pc.rep.power'), '${num1(g['consumo_w'])} / ${num1(g['limite_w'], ' W')}'),
          row(Texts.t('pc.rep.freq'), '${num1(g['frequenza_mhz'])} / ${num1(g['frequenza_vram_mhz'], ' MHz')}'),
          row(Texts.t('pc.rep.pstate'), '${g['pstate'] ?? Texts.t('pc.na')}'),
          row(Texts.t('pc.rep.driver'), '${g['driver'] ?? Texts.t('pc.na')}'),
        ]);
      }
      final procs = _list(pc['gpu_processi']);
      if (procs.isNotEmpty) {
        children.addAll([title('pc.rep.gpuprocs'), Text([for (final p in procs) '${p['nome']}${p['vram_mb'] is num ? ' (${num1(p['vram_mb'], ' MB')})' : ''}'].join(', '))]);
      }
      final disks = _list(pc['dischi']);
      if (disks.isNotEmpty) {
        children.add(title('pc.rep.disks'));
        for (final d in disks) {
          children.add(row('${d['unita']}', Texts.t('pc.rep.diskfree', [num1(d['libero_gb']), num1(d['totale_gb'], ' GB')])));
        }
      }
      final heavy = _list(pc['processi_piu_pesanti']);
      if (heavy.isNotEmpty) {
        children.add(title('pc.rep.heavy'));
        for (final p in heavy) {
          children.add(row('${p['nome']}', num1(p['ram_mb'], ' MB')));
        }
      }
      final sessions = pc['sessioni_utente'];
      if (sessions is List && sessions.isNotEmpty) {
        final atPc = sessions.any((s) => '$s'.contains('Active') && '$s'.contains('console'));
        children.addAll([
          title('pc.rep.sessions'),
          if (atPc) Text(Texts.t('pc.rep.atpc'), key: const ValueKey('pc-at-pc'), style: const TextStyle(color: Colors.amberAccent)),
          for (final s in sessions) Text('$s', style: theme.textTheme.bodySmall),
        ]);
      }
      children.add(Padding(padding: const EdgeInsets.only(top: 12), child: Text(Texts.t('pc.rep.limits'), style: theme.textTheme.bodySmall)));
    }

    if (rasp.isNotEmpty) {
      children.addAll([
        title('pc.rep.rasp'),
        row(Texts.t('pc.rep.temp'), num1(rasp['temperatura_c'], ' °C')),
        row(Texts.t('pc.rep.ram'), '${num1(raspRam['disponibile_mb'])} / ${num1(raspRam['totale_mb'], ' MB')} (${num1(raspRam['uso_percento'], ' %')})'),
        row(Texts.t('pc.rep.card'), '${num1(card['libero_gb'])} / ${num1(card['totale_gb'], ' GB')}'),
        row(Texts.t('pc.rep.wifi'), num1(wifi['segnale_dbm'], ' dBm')),
        row(Texts.t('pc.rep.up'), num1(rasp['acceso_da_ore'], ' h')),
        if (power['tensione_bassa_ora'] == true) Padding(padding: const EdgeInsets.only(top: 4), child: Text(Texts.t('pc.rep.lowvolt'), key: const ValueKey('pc-lowvolt'), style: const TextStyle(color: Colors.amberAccent))),
      ]);
    }
    return Card(child: Padding(padding: const EdgeInsets.all(12), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: children)));
  }
}
