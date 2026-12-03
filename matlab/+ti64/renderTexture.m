function renderTexture(odfId, spec, h5scatter, out)
% RENDERTEXTURE  Pole figures or inverse pole figures of a stored ODF in the style of XRD_part2.m (phase 6.7):
%   contoured density (MRD) and / or scatter, equal-area, upper hemisphere, antipodal, one colour range for the whole
%   figure (setColorRange equal), turbo, sample-direction labels with a white background; saved as `out` and, for a
%   PNG, also as a MATLAB .fig next to it (XRD_part2.m: .fig + PNG). Same content as PymtexTexture.render_texture.
%   spec: kind 'pf'|'ipf', labels (cell: titles), titlesLatex (cell: titles for the LaTeX interpreter, Miller-Bravais
%         with overbars and no braces, fix 6.8.3), hkl (cell of index vectors, pf), vectors (n x 3, ipf),
%         mode 'density'|'scatter'|'both', axisLabels {x y z}, clim [lo hi] or [], title, widthCm, dpi,
%         colormap (name), cmap (n x 3 RGB: used when MATLAB has no function of that name), cbarHeight (0.2 .. 1)
%   h5scatter: '' or an HDF5 file with /quat (k x 4) orientations in the frame for the scatter.
S = ti64.store('get', odfId);
odf = S.odf; cs = S.cs;
dens = any(strcmp(spec.mode, {'density', 'both'}));
sc = any(strcmp(spec.mode, {'scatter', 'both'})) && ~isempty(h5scatter);
if sc
  Q = h5read(h5scatter, '/quat')';
  ori = orientation(quaternion(Q(:, 1), Q(:, 2), Q(:, 3), Q(:, 4)), cs);
end
pC = plottingConvention(zvector, xvector);                % specimen frame: x east, y north, z out of the screen
n = numel(spec.labels);
f = figure('Visible', 'off', 'Color', 'w', 'Units', 'centimeters', ...
  'Position', [0 0 spec.widthCm spec.widthCm / max(n, 1) * 1.25 + 1]);
if strcmp(spec.kind, 'pf')
  h = cellfun(@(x) millerOf(x, cs), spec.hkl, 'UniformOutput', false);
  if dens
    plotPDF(odf, h, 'contourf', 'antipodal', 'upper', 'projection', 'eangle', pC);
  else
    plotPDF(ori, h, 'antipodal', 'upper', 'projection', 'eangle', pC, 'MarkerSize', 2, 'MarkerColor', [0.12 0.23 0.45]);
  end
  if dens && sc
    hold on
    plotPDF(ori, h, 'antipodal', 'upper', 'projection', 'eangle', pC, 'MarkerSize', 0.7, 'MarkerColor', 'k', ...
      'add2all');
    hold off
  end
  % MTEX's own X / Y / Z letters are replaced by the specimen-direction labels (XRD_part2.m: annotate)
  % (removed again just before saving: MTEX redraws them when the layout changes, fix 6.8.3)
  removeMtexAxisLetters(f, cellstr(spec.axisLabels));

  annotate([xvector, yvector, zvector], 'label', cellstr(spec.axisLabels), 'BackgroundColor', 'w');
else
  V = spec.vectors;
  r = vector3d(V(:, 1), V(:, 2), V(:, 3));
  if dens
    plotIPDF(odf, r, 'contourf', 'antipodal');
  else
    plotIPDF(ori, r, 'antipodal', 'MarkerSize', 2, 'MarkerColor', [0.12 0.23 0.45]);
  end
  if dens && sc
    hold on
    plotIPDF(ori, r, 'antipodal', 'MarkerSize', 0.7, 'MarkerColor', 'k', 'add2all');
    hold off
  end
end
mf = gcm;
for k = 1:min(n, numel(mf.children))
  if isfield(spec, 'titlesLatex')
    title(mf.children(k), spec.titlesLatex{k}, 'Interpreter', 'latex');
  else
    title(mf.children(k), spec.labels{k}, 'Interpreter', 'none');
  end
end
if dens
  if isempty(spec.clim)
    setColorRange('equal');
  else
    setColorRange(double(spec.clim(:)'));
  end
  if isfield(spec, 'colormap') && any(strcmp(spec.colormap, {'turbo', 'parula', 'jet', 'hot', 'gray'}))
    colormap(feval(spec.colormap, 256));
  elseif isfield(spec, 'cmap')
    colormap(double(spec.cmap));
  else
    colormap(turbo(256));
  end
  mtexColorbar('title', 'MRD');
  if isfield(spec, 'cbarHeight') && spec.cbarHeight < 1      % colour-bar height (fix 6.8.3 item 10)
    drawnow;
    for cb = findall(f, 'Type', 'ColorBar')'
      pos = cb.Position; h = pos(4) * double(spec.cbarHeight);
      cb.Position = [pos(1), pos(2) + (pos(4) - h) / 2, pos(3), h];
    end
  end
end

if ~isempty(spec.title), sgtitle(f, spec.title, 'FontSize', 9, 'Interpreter', 'none'); end
if strcmp(spec.kind, 'pf'), drawnow; removeMtexAxisLetters(f, cellstr(spec.axisLabels)); end
ti64.plot.saveFigure(f, out, spec.dpi);
[p, nm, ext] = fileparts(char(out));
if strcmpi(ext, '.png')
  ti64.plot.saveFigure(f, fullfile(p, [nm '.fig']), spec.dpi);
end
close(f);
end

function removeMtexAxisLetters(f, keep)
% MTEX's own X / Y / Z letters (plotPDF and annotate add them, plain or LaTeX); a user label that happens to be a
% single letter X / Y / Z is kept
% (findall's -regexp does not work on 'String' in R2025b: filter by hand)
t = findall(f, 'Type', 'text');
isLetter = @(s) ~isempty(regexp(s, '^\$?(\vec\{)?\{?[XYZxyz]\}?\}?\$?$', 'once'));
t = t(arrayfun(@(o) ischar(o.String) && isLetter(o.String) && ~any(strcmp(o.String, keep)), t));

delete(t);
end


function h = millerOf(x, cs)

x = num2cell(double(x(:)'));
h = Miller(x{:}, cs);
end
