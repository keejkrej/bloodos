const PREVIEW_LIMIT = 25

export function preview(csv) {
  const [header, ...lines] = csv.trim().split("\n")
  const keys = header.split(",")

  return lines.slice(0, PREVIEW_LIMIT).map(line => {
    const fields = line.split(",")
    return Object.fromEntries(
      keys.map((key, index) => [key, fields[index]])
    )
  })
}
