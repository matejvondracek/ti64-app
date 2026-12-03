function renderElastic(h5in, spec, out)
% RENDERELASTIC  E(direction), one figure per part (fix 6.8.3; same content as PymtexTexture.render_elastic):
%   'projection' = stereographic upper hemisphere of the out-of-page axis in the style of stereograph_settings.m
%   (dotted centre cross, bold axis labels), 'sphere' = 3D surface. Vectors arrive in VIEW coordinates (x right,
%   y up, z out of the page; Python rotates the frame). Each axis is labelled once, at its end, with its E when
%   spec.showValues; named directions on +x / +y / out are not labelled again. Colour bar 'E (GPa)' in its own place
%   beside the plot, height spec.cbarHeight of the plot, decimal points. Saved as `out` and, for a PNG, also as .fig.
%   h5in: /E (n_rho x n_phi), /rho, /phi (same size, rad), /E3, /theta3, /phi3 (full sphere), /cmap (n x 3)
%   spec: part, axisLabels {x y z}, axisE [3], showValues, markerLabels (cell), markerVectors (m x 3), markerE (m),
%         clim [lo hi], cbarHeight, colormap (name), title, widthCm, dpi
E = h5read(h5in, '/E')'; rho = h5read(h5in, '/rho')'; phi = h5read(h5in, '/phi')';
E3 = h5read(h5in, '/E3')'; th3 = h5read(h5in, '/theta3')'; ph3 = h5read(h5in, '/phi3')';
cmap = h5read(h5in, '/cmap')';
if any(strcmp(spec.colormap, {'turbo', 'parula', 'jet', 'hot', 'gray'})), cmap = feval(spec.colormap, 256); end
lo = double(spec.clim(1)); hi = double(spec.clim(2)); if hi <= lo, hi = lo + 1e-6; end
lab = cellstr(spec.axisLabels);
val = cell(1, 3);
for k = 1:3
  if spec.showValues, val{k} = sprintf('%.1f', spec.axisE(k)); else, val{k} = ''; end
end
wCm = double(spec.widthCm); hCm = 0.78 * wCm;
f = figure('Visible', 'off', 'Color', 'w', 'Units', 'centimeters', 'Position', [0 0 wCm hCm]);
side = 0.80 * hCm / wCm;
box = [0.04 0.10 side 0.80];
if strcmp(spec.part, 'projection')
  ax = axes(f, 'Position', box);
  r = tan(rho / 2);                                        % stereographic projection
  surf(ax, r .* cos(phi), r .* sin(phi), zeros(size(rho)), E, 'EdgeColor', 'none', 'FaceColor', 'interp');
  view(ax, 2); hold(ax, 'on');
  t = linspace(-1, 1, 41);
  plot(ax, t, zeros(size(t)), 'k.', 'MarkerSize', 5);
  plot(ax, zeros(size(t)), t, 'k.', 'MarkerSize', 5);
  text(ax, 1.05, 0, lab{1}, 'HorizontalAlignment', 'left', 'VerticalAlignment', 'bottom', 'FontWeight', 'bold', ...
    'FontSize', 8, 'Interpreter', 'none');
  text(ax, 1.05, -0.01, val{1}, 'HorizontalAlignment', 'left', 'VerticalAlignment', 'top', 'FontSize', 7);
  text(ax, -0.03, 1.05, lab{2}, 'HorizontalAlignment', 'right', 'VerticalAlignment', 'bottom', 'FontWeight', 'bold', ...
    'FontSize', 8, 'Interpreter', 'none');
  text(ax, 0.03, 1.05, val{2}, 'HorizontalAlignment', 'left', 'VerticalAlignment', 'bottom', 'FontSize', 7);
  zt = lab{3}; if ~isempty(val{3}), zt = sprintf('%s\n%s', zt, val{3}); end
  text(ax, 0.06, 0.06, zt, 'HorizontalAlignment', 'left', 'VerticalAlignment', 'bottom', 'FontWeight', 'bold', ...
    'FontSize', 7, 'BackgroundColor', 'w', 'Margin', 1, 'Interpreter', 'none');
  M = spec.markerVectors;
  for k = 1:numel(spec.markerLabels)
    v = M(k, :) / norm(M(k, :)); if v(3) < 0, v = -v; end
    rr = tan(acos(min(max(v(3), -1), 1)) / 2); a = atan2(v(2), v(1));
    plot(ax, rr * cos(a), rr * sin(a), 'o', 'MarkerFaceColor', 'w', 'MarkerEdgeColor', 'k', 'MarkerSize', 4);
    if v(1) > 0.999 || v(2) > 0.999 || v(3) > 0.999, continue; end   % labelled at the axis end
    s = spec.markerLabels{k};
    if spec.showValues, s = sprintf('%s\n%.1f', s, spec.markerE(k)); end
    text(ax, rr * cos(a) + 0.03, rr * sin(a) + 0.03, s, 'FontSize', 6, 'BackgroundColor', 'w', 'Margin', 0.5, ...
      'VerticalAlignment', 'bottom', 'Interpreter', 'none');
  end
  axis(ax, 'equal', 'off'); xlim(ax, [-1.08 1.08]); ylim(ax, [-1.08 1.08]);
  clim(ax, [lo hi]); colormap(ax, cmap);
else
  ax = axes(f, 'Position', box);
  vx = E3 .* sin(th3) .* cos(ph3); vy = E3 .* sin(th3) .* sin(ph3); vz = E3 .* cos(th3);
  % view x right, y up, z out of the page -> data (x, -z, y), camera from the front (-y), tilted
  surf(ax, vx, -vz, vy, E3, 'EdgeColor', 'none', 'FaceColor', 'interp');
  hold(ax, 'on'); axis(ax, 'equal', 'off'); clim(ax, [lo hi]); colormap(ax, cmap);
  m = max(E3(:)); D = [1 0 0; 0 0 1; 0 -1 0];             % view axes x / y / z in data coordinates
  for k = 1:3
    d = D(k, :);
    plot3(ax, [0 1.25 * m * d(1)], [0 1.25 * m * d(2)], [0 1.25 * m * d(3)], 'k-');
    s = lab{k}; if ~isempty(val{k}), s = sprintf('%s\n%s', s, val{k}); end
    text(ax, 1.32 * m * d(1), 1.32 * m * d(2), 1.32 * m * d(3), s, 'FontSize', 7, 'FontWeight', 'bold', ...
      'HorizontalAlignment', 'center', 'Interpreter', 'none');
  end
  view(ax, 26, 18);
  lim = 1.1 * m; xlim(ax, [-lim lim]); ylim(ax, [-lim lim]); zlim(ax, [-lim lim]);
end
hgt = 0.80 * double(spec.cbarHeight);
cb = colorbar(ax, 'Position', [box(1) + side + 0.12, 0.10 + (0.80 - hgt) / 2, 0.03, hgt]);
cb.Label.String = 'E (GPa)'; cb.FontSize = 7; cb.Label.FontSize = 8;
cb.Ticks = linspace(lo, hi, 6);
cb.TickLabels = compose('%.1f', cb.Ticks);              % decimal points (fix 6.8.3 item 9)
set(ax, 'Position', box);                               % colorbar() may have shrunk the axes
if ~isempty(spec.title), sgtitle(f, spec.title, 'FontSize', 9, 'Interpreter', 'none'); end
ti64.plot.saveFigure(f, out, spec.dpi);
[p, nm, ext] = fileparts(char(out));
if strcmpi(ext, '.png'), ti64.plot.saveFigure(f, fullfile(p, [nm '.fig']), spec.dpi); end
close(f);
end
