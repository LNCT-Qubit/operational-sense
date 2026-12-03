export interface EquipmentClassOption {
  id: string;
  name: string;
  subsystems: string[];
  models: string[];
}

export const EQUIPMENT_TAXONOMY: EquipmentClassOption[] = [
  {
    id: 'EQ-PUMP',
    name: 'Centrifugal Pump',
    subsystems: [
      'Bearing Assembly',
      'Mechanical Seal',
      'Hydraulic End',
      'Drive Train',
      'Suction Line',
      'Shaft Assembly',
      'Suction and Priming',
    ],
    models: ['Kirloskar DB-100', 'KSB MegaCPK', 'Grundfos CR-32', 'Goulds 3196', 'Flowserve Mark 3', 'Ebara 3M Series'],
  },
  {
    id: 'EQ-MOTOR',
    name: 'Three-Phase Induction Motor',
    subsystems: [
      'Stator & Windings',
      'Bearing Assembly',
      'Rotor Assembly',
      'Cooling System',
      'Terminal Box',
      'Mounting and Foundation',
      'Power Supply',
      'Rotor-Stator Interface',
    ],
    models: ['ABB M3BP 160L', 'Siemens 1LE1', 'Crompton Greaves IE3', 'WEG W22 Premium', 'Marathon Blue Max', 'Schneider Process Motors'],
  },
  {
    id: 'EQ-COMP',
    name: 'Rotary Screw Air Compressor',
    subsystems: [
      'Air End',
      'Oil Separation System',
      'Air Intake',
      'Cooling System',
      'Capacity Control',
      'Air-Oil Circuit',
      'Oil System',
      'Condensate Management',
    ],
    models: ['Atlas Copco GA-37', 'Kaeser BSD 75', 'Ingersoll Rand R-50', 'ELGi EG-37', 'Sullair LS-160', 'Gardner Denver ESM 30', 'BOGE S 50-4'],
  },
];
