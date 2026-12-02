import 'native_orders_api.dart';
import 'package:flutter/material.dart';
import 'demo_trip_store.dart';
import 'passenger_demo.dart';
import 'passenger_extra_services.dart';
import 'passenger_orders_demo.dart';
import 'first_ride_wheel_demo.dart';
import 'vilnius_evening_backdrop.dart';
import 'brand_logo.dart';
import 'app_language.dart';

/// The first screen after choosing the passenger role.
/// Taxi and transfer are separate entry choices, not a control inside booking.
class PassengerRideEntry extends StatelessWidget {
  const PassengerRideEntry({
    super.key,
    this.enableMapTiles = true,
    this.ordersApi,
    required this.tripStore,
    this.onSignOut,
    this.onBackToCabinets,
  });

  final NativeOrdersApi? ordersApi;
  final bool enableMapTiles;
  final DemoTripStore? tripStore;
  final VoidCallback? onSignOut;
  final VoidCallback? onBackToCabinets;

  void _open(BuildContext context, String type, {bool advanceBooking = false,
      DateTime? advanceDate, TimeOfDay? advanceTime}) {
    Navigator.push(context, MaterialPageRoute<void>(
      builder: (_) => PdPassengerLanguageScope(
        child: PassengerDemo(
          ordersApi: ordersApi,
          enableMapTiles: enableMapTiles,
          tripStore: tripStore,
          initialRideType: type,
          initialAdvanceBooking: advanceBooking,
          initialAdvanceDate: advanceDate,
          initialAdvanceTime: advanceTime,
        ),
      ),
    ));
  }

  void _openDelivery(BuildContext context) {
    final store = tripStore;
    if (ordersApi == null && store == null) return;
    Navigator.push(context, MaterialPageRoute<void>(
      builder: (_) => PdPassengerLanguageScope(
        child: PassengerExtraServices(
          type: ExtraServiceType.delivery,
          tripStore: store,
          ordersApi: ordersApi,
        ),
      ),
    ));
  }

  /// Advance booking is available for both ride types. Pick date/time before
  /// opening the address and trip details form.
  Future<void> _startAdvanceBooking(BuildContext context) async {
    final type = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      builder: (sheetContext) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text(pdTr(context, 'Что бронируем заранее?',
                'Ką rezervuojate iš anksto?', 'What would you like to book?'),
              style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 16),
            ListTile(
              key: const Key('advance-choose-taxi'),
              leading: const Icon(Icons.local_taxi),
              title: Text(pdLabel(context, 'Такси')),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.pop(sheetContext, 'Такси'),
            ),
            ListTile(
              key: const Key('advance-choose-transfer'),
              leading: const Icon(Icons.directions_car_filled),
              title: Text(pdLabel(context, 'Трансфер')),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.pop(sheetContext, 'Трансфер'),
            ),
          ]),
        ),
      ),
    );
    if (type == null || !context.mounted) return;
    final now = DateTime.now();
    final selectedDate = await showDatePicker(
      context: context,
      initialDate: DateUtils.dateOnly(now),
      firstDate: DateUtils.dateOnly(now),
      lastDate: DateUtils.dateOnly(now).add(const Duration(days: 365)),
      helpText: pdTr(context, 'Дата предварительного заказа',
          'Išankstinio užsakymo data', 'Advance booking date'),
    );
    if (selectedDate == null || !context.mounted) return;
    final selectedTime = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(now),
      helpText: pdTr(context, 'Время подачи',
          'Paėmimo laikas', 'Pickup time'),
    );
    if (selectedTime == null || !context.mounted) return;
    _open(context, type, advanceBooking: true,
      advanceDate: selectedDate, advanceTime: selectedTime);
  }

  void _openTrips(BuildContext context) {
    final api = ordersApi;
    final store = tripStore;
    if (api == null && store == null) return;
    Navigator.push(context, MaterialPageRoute<void>(
      builder: (_) => PdPassengerLanguageScope(
        child: api != null
            ? NativeOrdersHistory(api: api)
            : PassengerOrdersDemo(tripStore: store!),
      ),
    ));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    drawer: Drawer(
      child: SafeArea(
        child: ListView(
          padding: EdgeInsets.zero,
          children: [
            const ListTile(title: Text('PRIVATE DRIVE')),
            const Divider(),
            ListTile(
              key: const Key('passenger-menu-trips'),
              leading: const Icon(Icons.receipt_long_outlined),
              title: Text(pdTr(context, 'Мои поездки', 'Mano kelionės', 'My trips')),
              enabled: ordersApi != null || tripStore != null,
              onTap: ordersApi == null && tripStore == null ? null : () {
                Navigator.pop(context);
                _openTrips(context);
              },
            ),
            ListTile(
              key: const Key('passenger-menu-advance'),
              leading: const Icon(Icons.event_available_outlined),
              title: Text(pdTr(context, 'Предзаказ', 'Išankstinis užsakymas', 'Advance booking')),
              onTap: () {
                Navigator.pop(context);
                _startAdvanceBooking(context);
              },
            ),
            if (const bool.fromEnvironment('PD_ISOLATED_DEVICE_QA') ||
                const bool.fromEnvironment('PD_INTERNAL_QA'))
              ListTile(
                key: const Key('passenger-menu-lucky-moment'),
                leading: const Icon(Icons.auto_awesome_outlined),
                title: Text(pdTr(context, 'Миг удачи', 'Sėkmės akimirka', 'Lucky moment')),
                onTap: () {
                  Navigator.pop(context);
                  Navigator.push(context, MaterialPageRoute<void>(
                    builder: (_) => const PdPassengerLanguageScope(child: FirstRideWheelDemo()),
                  ));
                },
              ),
            if (onBackToCabinets != null)
              ListTile(
                leading: const Icon(Icons.arrow_back),
                title: Text(pdTr(context, 'Назад', 'Atgal', 'Back')),
                onTap: () {
                  Navigator.pop(context);
                  onBackToCabinets!();
                },
              ),
          ],
        ),
      ),
    ),
    appBar: AppBar(title: Text('PRIVATE DRIVE · ${pdLabel(context, 'Пассажир')}'),
      leading: Builder(builder: (menuContext) => IconButton(
        key: const Key('passenger-menu'),
        icon: const Icon(Icons.menu),
        tooltip: pdTr(context, 'Меню', 'Meniu', 'Menu'),
        onPressed: () => Scaffold.of(menuContext).openDrawer(),
      )),
      actions: [
        const PdLanguageMenu(),
        if (onSignOut != null)
          IconButton(
            key: const Key('passenger-sign-out'),
            tooltip: 'Выйти',
            icon: const Icon(Icons.logout),
            onPressed: onSignOut,
          ),
      ]),
    body: Stack(fit: StackFit.expand, children: [
      const VilniusEveningBackdrop(brightPassenger: true),
      SafeArea(child: Center(child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 460),
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Center(
              child: PrivateDriveBrandLogo(
                size: 196, transparentBackground: true)),
            const SizedBox(height: 16),
            SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                key: const Key('passenger-entry-advance-booking'),
                style: FilledButton.styleFrom(
                  backgroundColor: const Color(0xFFE5C57B),
                  foregroundColor: const Color(0xFF17130C),
                  padding: const EdgeInsets.symmetric(vertical: 17, horizontal: 12),
                  textStyle: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800),
                ),
                icon: const Icon(Icons.event_available_outlined),
                label: Text(pdTr(context, 'Предварительный заказ',
                    'Išankstinis užsakymas', 'Advance booking')),
                onPressed: () => _startAdvanceBooking(context),
              ),
            ),
            const SizedBox(height: 8),
            Text(pdTr(context, 'Забронируй поездку заранее — выбери дату и время',
                'Užsisakyk kelionę iš anksto — pasirink datą ir laiką',
                'Book ahead — choose your date and time'),
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
            const SizedBox(height: 16),
            Text(pdLabel(context, 'Выбери тип поездки'),
              key: const Key('passenger-entry-title'),
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 25, fontWeight: FontWeight.bold)),
            const SizedBox(height: 12),
            Card(child: ListTile(
              key: const Key('passenger-entry-taxi'),
              leading: const Icon(Icons.local_taxi, size: 36),
              title: Text(pdLabel(context, 'Такси')),
              subtitle: Text(pdLabel(context, 'Поездка по городу и другие направления')),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => _open(context, 'Такси'),
            )),
            const SizedBox(height: 12),
            Card(child: ListTile(
              key: const Key('passenger-entry-transfer'),
              leading: const Icon(Icons.directions_car_filled, size: 36),
              title: Text(pdLabel(context, 'Трансфер')),
              subtitle: Text(pdLabel(context, 'Междугородние поездки и аэропорты')),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => _open(context, 'Трансфер'),
            )),
            const SizedBox(height: 12),
            Card(child: ListTile(
              key: const Key('passenger-entry-delivery'),
              leading: const Icon(Icons.local_shipping_outlined, size: 36),
              title: Text(pdTr(context, 'Доставка',
                  'Pristatymas', 'Delivery')),
              subtitle: Text(pdTr(context, 'Доставка товаров · 20 €',
                  'Prekių pristatymas · 20 €', 'Goods delivery · €20')),
              trailing: const Icon(Icons.chevron_right),
              enabled: ordersApi != null || tripStore != null,
              onTap: ordersApi != null || tripStore != null ? () => _openDelivery(context) : null,
            )),
            const SizedBox(height: 20),
            Text(ordersApi != null ? 'Заказы передаются диспетчеру. Оплата пока недоступна.' : pdLabel(context, 'Тестовый режим. Реальные заказы и оплата выключены.'),
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 12)),
          ])),
      ),
    ))),
    ]),
  );
}
