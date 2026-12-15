export type EvidenceStrength = 'Strong' | 'Moderate' | 'Limited' | 'No evidence';

export interface SubsystemOption {
  code: string;
  name: string;
  legacyAliases: string[];
}

export interface EquipmentClassOption {
  id: string;
  name: string;
  subsystems: string[];
  canonicalSubsystems: SubsystemOption[];
  models: string[];
  illustrativeModels: string[];
}

export const RISK_TIER_META: Record<
  1 | 2 | 3,
  {
    tier: 1 | 2 | 3;
    label: string;
    shortBadge: string;
    requiresApproval: boolean;
    description: string;
  }
> = {
  1: {
    tier: 1,
    label: 'Tier 1 · Low Risk',
    shortBadge: 'Tier 1 · Zero-Risk Visual',
    requiresApproval: false,
    description: 'Zero-risk external visual, auditory, or indicator check.',
  },
  2: {
    tier: 2,
    label: 'Tier 2 · Measurement',
    shortBadge: 'Tier 2 · Non-Invasive Measurement',
    requiresApproval: false,
    description: 'Non-invasive instrumentation reading (temp, pressure, current, vibration).',
  },
  3: {
    tier: 3,
    label: 'Tier 3 · Safety-Critical — Supervisor Approval & LOTO Required',
    shortBadge: 'Tier 3 · Supervisor Approval & LOTO Required',
    requiresApproval: true,
    description: 'Intrusive disassembly or hazardous energy isolation requiring Supervisor Approval & LOTO.',
  },
};

const RAW_TAXONOMY: Array<{
  id: string;
  name: string;
  canonicalSubsystems: SubsystemOption[];
  models: string[];
}> = [
  {
    id: 'EQ-PUMP',
    name: 'Centrifugal Pump',
    canonicalSubsystems: [
      { code: 'SUB-PUMP-01', name: 'Bearing Assembly', legacyAliases: ['Bearing Assembly'] },
      { code: 'SUB-PUMP-02', name: 'Mechanical Seal', legacyAliases: ['Mechanical Seal'] },
      {
        code: 'SUB-PUMP-03',
        name: 'Hydraulic End',
        legacyAliases: ['Hydraulic End', 'Impeller and casing', 'Impeller and drive assembly'],
      },
      {
        code: 'SUB-PUMP-04',
        name: 'Drive Train & Shaft',
        legacyAliases: ['Drive Train', 'Shaft Assembly', 'Motor protection and pump system'],
      },
      {
        code: 'SUB-PUMP-05',
        name: 'Suction & Priming',
        legacyAliases: ['Suction Line', 'Suction and Priming'],
      },
    ],
    models: ['Kirloskar DB-100', 'KSB MegaCPK', 'Grundfos CR-32', 'Goulds 3196', 'Flowserve Mark 3', 'Ebara 3M Series'],
  },
  {
    id: 'EQ-MOTOR',
    name: 'Three-Phase Induction Motor',
    canonicalSubsystems: [
      { code: 'SUB-MOT-01', name: 'Bearing Assembly', legacyAliases: ['Bearing Assembly'] },
      { code: 'SUB-MOT-02', name: 'Stator & Windings', legacyAliases: ['Stator & Windings'] },
      {
        code: 'SUB-MOT-03',
        name: 'Rotor & Air Gap',
        legacyAliases: ['Rotor Assembly', 'Rotor-Stator Interface'],
      },
      {
        code: 'SUB-MOT-04',
        name: 'Cooling & Mechanical Mount',
        legacyAliases: ['Cooling System', 'Mounting and Foundation', 'Coupling'],
      },
      {
        code: 'SUB-MOT-05',
        name: 'Power Supply, Starter & Controls',
        legacyAliases: [
          'Power Supply',
          'Terminal Box',
          'Starter circuit and motor supply',
          'Motor and overload protection',
          'Variable-frequency drive and motor',
        ],
      },
    ],
    models: ['ABB M3BP 160L', 'Siemens 1LE1', 'Crompton Greaves IE3', 'WEG W22 Premium', 'Marathon Blue Max', 'Schneider Process Motors'],
  },
  {
    id: 'EQ-COMP',
    name: 'Rotary Screw Air Compressor',
    canonicalSubsystems: [
      {
        code: 'SUB-COMP-01',
        name: 'Air End & Drive Assembly',
        legacyAliases: ['Air End', 'Drive assembly and compressor element', 'Drive coupling and motor'],
      },
      {
        code: 'SUB-COMP-02',
        name: 'Cooling & Oil System',
        legacyAliases: ['Cooling System', 'Oil System'],
      },
      {
        code: 'SUB-COMP-03',
        name: 'Air-Oil Separation & Intake',
        legacyAliases: ['Oil Separation System', 'Air Intake', 'Air-Oil Circuit'],
      },
      {
        code: 'SUB-COMP-04',
        name: 'Capacity & Pressure Controls',
        legacyAliases: ['Capacity Control', 'Pressure control system', 'Controls and Instrumentation'],
      },
      { code: 'SUB-COMP-05', name: 'Condensate Management', legacyAliases: ['Condensate Management'] },
    ],
    models: ['Atlas Copco GA-37', 'Kaeser BSD 75', 'Ingersoll Rand R-50', 'ELGi EG-37', 'Sullair LS-160', 'Gardner Denver ESM 30', 'BOGE S 50-4'],
  },
];

export const EQUIPMENT_TAXONOMY: EquipmentClassOption[] = RAW_TAXONOMY.map((cls) => ({
  id: cls.id,
  name: cls.name,
  subsystems: cls.canonicalSubsystems.map((s) => s.name),
  canonicalSubsystems: cls.canonicalSubsystems,
  models: cls.models,
  illustrativeModels: cls.models,
}));

function norm(v?: string): string {
  return String(v ?? '')
    .trim()
    .toLowerCase()
    .replace(/\s+/g, ' ');
}

export function resolveEquipmentClass(classIdOrLabel?: string): EquipmentClassOption | undefined {
  const key = norm(classIdOrLabel);
  if (!key) return undefined;
  const exact = EQUIPMENT_TAXONOMY.find((c) => norm(c.id) === key || norm(c.name) === key);
  if (exact) return exact;
  if (/eq-motor|\bmotor\b/i.test(key)) return EQUIPMENT_TAXONOMY.find((c) => c.id === 'EQ-MOTOR');
  if (/eq-comp|\bcomp(?:ressor)?\b/i.test(key)) return EQUIPMENT_TAXONOMY.find((c) => c.id === 'EQ-COMP');
  if (/eq-pump|\bpump\b/i.test(key)) return EQUIPMENT_TAXONOMY.find((c) => c.id === 'EQ-PUMP');
  return undefined;
}

export function getSubsystemsForClass(classIdOrLabel?: string): SubsystemOption[] {
  return resolveEquipmentClass(classIdOrLabel)?.canonicalSubsystems ?? [];
}

function matchSubsystemInList(list: SubsystemOption[], target: string): SubsystemOption | null {
  for (const sub of list) {
    if (norm(sub.code) === target || norm(sub.name) === target) return sub;
    if (sub.legacyAliases.some((alias) => norm(alias) === target)) return sub;
  }
  return null;
}

export function normalizeSubsystem(classIdOrLabel?: string, rawSubsystem?: string): SubsystemOption | null {
  const target = norm(rawSubsystem);
  if (!target) return null;

  const cls = resolveEquipmentClass(classIdOrLabel);
  if (cls) {
    const matched = matchSubsystemInList(cls.canonicalSubsystems, target);
    if (matched) return matched;
  }

  for (const c of EQUIPMENT_TAXONOMY) {
    const matched = matchSubsystemInList(c.canonicalSubsystems, target);
    if (matched) return matched;
  }
  return null;
}
