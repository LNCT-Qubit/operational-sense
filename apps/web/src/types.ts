export type Status = 'Pending' | 'Approved' | 'Rejected'
export type Decision = Exclude<Status, 'Pending'>

export interface Case {
  id: string
  equipment: string
  issue: string
  by: string
  byName?: string | null
  byEmail?: string | null
  byRole?: string | null
  status: Status
  mode?: 'voice' | 'text'
  subsystem?: string
  operatingCondition?: string
  observation?: string
  probableCause?: string
  actionTaken?: string
  partsUsed?: string
  safetyNotes?: string
  reviewComment?: string | null
  createdAt?: string
  caseId?: string | null
  recordingId?: string | null
  transcriptionText?: string | null
  attachmentsCount?: number
}

export type Draft = Omit<Case, 'status'>
