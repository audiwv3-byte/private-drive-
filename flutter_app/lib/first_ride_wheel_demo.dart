import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'app_language.dart';

class FirstRideWheelDemo extends StatefulWidget {
  const FirstRideWheelDemo({super.key});

  @override
  State<FirstRideWheelDemo> createState() => _FirstRideWheelDemoState();
}

class _FirstRideWheelDemoState extends State<FirstRideWheelDemo> {
  static const percentages = [5, 10, 15, 20];
  static const duration = Duration(milliseconds: 850);
  final random = math.Random();
  double turns = 0;
  int? result;
  bool spinning = false;

  Future<void> spin() async {
    if (spinning) return;
    final sector = random.nextInt(percentages.length);
    final animate = !MediaQuery.disableAnimationsOf(context);
    setState(() {
      spinning = true;
      result = null;
      turns = turns.ceilToDouble() + 4 - sector / percentages.length;
    });
    if (animate) await Future<void>.delayed(duration);
    if (!mounted) return;
    setState(() {
      result = percentages[sector];
      spinning = false;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(pdTr(context, 'Миг удачи', 'Sėkmės akimirka', 'Lucky moment'))),
    body: SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Text(pdTr(context, 'Колесо первой поездки', 'Pirmos kelionės ratas', 'First ride wheel'),
            textAlign: TextAlign.center, style: Theme.of(context).textTheme.headlineSmall),
          const SizedBox(height: 12),
          Text(pdTr(context,
            'Демо. Результат не влияет на стоимость заказа.',
            'Demonstracija. Rezultatas nekeičia užsakymo kainos.',
            'Demo. The result does not change the ride price.'), textAlign: TextAlign.center),
          const SizedBox(height: 24),
          const Icon(Icons.arrow_drop_down, color: Color(0xffeac778)),
          Center(child: AnimatedRotation(
            turns: turns,
            duration: MediaQuery.disableAnimationsOf(context) ? Duration.zero : duration,
            curve: Curves.easeOutCubic,
            child: const SizedBox.square(
              dimension: 180, child: CustomPaint(painter: _WheelPainter())),
          )),
          const SizedBox(height: 20),
          if (result != null)
            Semantics(liveRegion: true, child: Text(pdTr(context,
              'Тестовый результат: $result%', 'Bandomasis rezultatas: $result%',
              'Demo result: $result%'), textAlign: TextAlign.center)),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: spinning ? null : spin,
            child: Text(pdTr(context, 'Крутить колесо', 'Sukti ratą', 'Spin the wheel')),
          ),
        ],
      ),
    ),
  );
}

class _WheelPainter extends CustomPainter {
  const _WheelPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final radius = size.width / 2;
    const colors = [Color(0xffeac778), Color(0xff795a2b)];
    const labels = ['5%', '10%', '15%', '20%'];
    for (var sector = 0; sector < labels.length; sector++) {
      final angle = math.pi * (sector - 1) / 2;
      canvas.drawArc(Rect.fromCircle(center: center, radius: radius),
        angle - math.pi / 4, math.pi / 2, true, Paint()..color = colors[sector % 2]);
      final text = TextPainter(text: TextSpan(text: labels[sector],
        style: TextStyle(fontWeight: FontWeight.bold,
          color: sector.isEven ? const Color(0xff241908) : Colors.white)),
        textDirection: TextDirection.ltr)..layout();
      final point = center + Offset(math.cos(angle), math.sin(angle)) * radius * .67;
      text.paint(canvas, point - Offset(text.width / 2, text.height / 2));
    }
  }

  @override
  bool shouldRepaint(covariant _WheelPainter oldDelegate) => false;
}
