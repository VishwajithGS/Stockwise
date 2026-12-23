/** Where a sale row came from. */
export const SALE_SOURCES = {
  IMPORTED: { label: 'Imported', tone: 'slate', hint: 'Dataset history before the start date, or a CSV import.' },
  SIMULATED: { label: 'Replayed', tone: 'blue', hint: 'Replayed from the dataset by the simulation clock.' },
  MANUAL: { label: 'Manual', tone: 'indigo', hint: 'Recorded by a user in the app.' },
}
