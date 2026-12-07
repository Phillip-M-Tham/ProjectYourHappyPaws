function [duty, integral] = heaterPI(target, temperature, integral, elapsed, maxDuty)
% Existing PI gains with the temperature-dependent duty limit from the Uno.
limit = maxDuty / 100;
err = target - temperature;
raw = 0.085 * err + integral;
if (raw < limit && err > 0) || (raw > 0 && err < 0)
    integral = min(0.25, max(0, integral + 0.0035 * err * elapsed));
end
duty = round(100 * min(limit, max(0, raw)));
end
