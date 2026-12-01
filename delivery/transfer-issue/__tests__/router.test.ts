import { DEFAULT_LABEL_COLOR, parseLabel, parseRouter } from '../src/router';

describe('parseRouter', () => {
  it('splits "LABEL:REPOSITORY" into a trigger label and a target repository', () => {
    expect(parseRouter('jahia-only:jahia-private')).toEqual({
      triggerLabel: 'jahia-only',
      targetRepo: 'jahia-private',
    });
  });

  it('uses a bare value as both the trigger label and the target repository', () => {
    expect(parseRouter('deleted-issues')).toEqual({
      triggerLabel: 'deleted-issues',
      targetRepo: 'deleted-issues',
    });
  });

  it('trims whitespace around both parts', () => {
    expect(parseRouter(' incident : ISMS-Product ')).toEqual({
      triggerLabel: 'incident',
      targetRepo: 'ISMS-Product',
    });
  });
});

describe('parseLabel', () => {
  it('splits "LABEL:HEXCOLOR" into a name and a color', () => {
    expect(parseLabel('moved:ff0000')).toEqual({ name: 'moved', color: 'ff0000' });
  });

  it('falls back to the default color when none is given', () => {
    expect(parseLabel('moved')).toEqual({ name: 'moved', color: DEFAULT_LABEL_COLOR });
  });
});
