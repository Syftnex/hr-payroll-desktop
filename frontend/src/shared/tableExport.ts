import { toast } from '@syftnex/ui'
import type { DataTableExportContext } from '@syftnex/ui'

function escapeCsv(value: unknown): string {
  const text = value === null || value === undefined ? '' : String(value)
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
}

/**
 * DataTable export handler: same CSV the table would download by
 * default, with a named file and a success toast so the user can
 * tell the export happened.
 */
export function tableCsvExport<T>(filename: string) {
  return ({ rows, columns }: DataTableExportContext<T>) => {
    const lines = [
      columns.map((column) => escapeCsv(column.headerLabel)).join(','),
      ...rows.map((row) =>
        columns.map((column) => escapeCsv(column.accessor?.(row))).join(','),
      ),
    ]
    const url = URL.createObjectURL(
      new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }),
    )
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = filename
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 4000)
    toast.success(`${filename} downloaded.`)
  }
}
