import { flagLabel, formatMoney, parseFlags, titleCase } from './format'

describe('format helpers', () => {
  it('formats money', () => expect(formatMoney(129.99)).toBe('$129.99'))
  it('parses backend flag JSON safely', () => {
    expect(parseFlags('["above_auto_limit"]')).toEqual(['above_auto_limit'])
    expect(parseFlags('not json')).toEqual([])
    expect(parseFlags('{"a":1}')).toEqual([])
  })
  it('labels known and unknown flags', () => {
    expect(flagLabel('frequent_refunds')).toBe('Frequent recent refunds')
    expect(flagLabel('new_risk')).toBe('new risk')
  })
  it('title-cases snake case', () => expect(titleCase('refund_issued')).toBe('Refund issued'))
})
