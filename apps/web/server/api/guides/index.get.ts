import library from "#research-library";
export default defineEventHandler(() =>
  library.map(({ blocks, toc, ...meta }) => meta),
);
