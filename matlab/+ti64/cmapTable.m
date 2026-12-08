function cm = cmapTable(c, n)
% CMAPTABLE  Colour map as an n x 3 table: a MATLAB colour map name (parula, turbo, jet, gray, hot) or a table the app
%   sends for colour maps MATLAB has no function for (viridis, plasma, inferno, cividis: matplotlib's tables,
%   fix 6.8.8 item 10). cm = ti64.cmapTable(c, n)
if isnumeric(c)
  cm = double(c);
  if size(cm, 2) ~= 3, cm = reshape(cm, [], 3); end
else
  cm = feval(char(c), n);
end
end
