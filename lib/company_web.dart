import 'package:flutter/material.dart';

import 'batlokoa_design.dart';
import 'staff_gateway_factory.dart';
import 'staff_portal.dart';

void main() {
  final gateway = createStaffGateway();
  runApp(MaterialApp(
    title: 'Batlokoa • Company operations',
    debugShowCheckedModeBanner: false,
    theme: BatlokoaDesign.theme(),
    home: StaffPortal(gateway: gateway),
  ));
}
