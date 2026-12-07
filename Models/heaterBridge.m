function heaterBridge
% Pygame updates a session file. MATLAB owns the serial port and the PI loop.
folder = getenv('PAWS_HEATER_SESSION');
port = getenv('PAWS_HEATER_PORT');
commands = fullfile(folder, 'command.txt');
result = fullfile(folder, 'sample.txt');
clock = tic;
connection = serialport(port, 115200, 'Timeout', 0.45);
configureTerminator(connection, 'LF');
cleanup = onCleanup(@() stopHeater(connection)); %#ok<NASGU>
pause(2);
flush(connection);
sample = exchange(connection, 'STOP');

sequence = -1;
lastRequest = toc(clock);
lastUpdate = lastRequest;
integral = 0;
sampleNumber = 0;
while toc(clock) - lastRequest < 20
    now = toc(clock);
    request = readCommand(commands);
    fresh = ~isempty(request) && request(1) > sequence;
    if fresh
        sequence = request(1);
        lastRequest = now;
        if request(2) == -1
            return
        end
    end
    sample = exchange(connection, 'READ');
    enable = fresh && request(2) == 1 && sample(4) == 0;
    if enable
        target = min(38, max(25, request(3)));
        [duty, integral] = heaterPI(target, sample(1), integral, min(0.75, now - lastUpdate), sample(5));
        sample = exchange(connection, sprintf('Q1 %d', duty));
    else
        integral = 0;
        if sample(3) > 0
            sample = exchange(connection, 'STOP');
        end
    end
    sampleNumber = sampleNumber + 1;
    publishSample(result, sampleNumber, sample);
    lastUpdate = now;
    pause(max(0, 0.5 - (toc(clock) - now)));
end
end

function request = readCommand(path)
request = [];
try
    values = sscanf(fileread(path), '%f');
    if numel(values) == 3 && all(isfinite(values))
        request = values;
    end
catch
    % A missing or unreadable heartbeat never authorizes heating.
end
end

function sample = exchange(connection, command)
writeline(connection, command);
reply = strsplit(strtrim(readline(connection)));
original = numel(reply) == 5 && strcmp(reply(1), 'PAWS-TCLAB-1');
current = numel(reply) == 6 && strcmp(reply(1), 'PAWS-TCLAB-2');
if ~original && ~current
    error('Paws:TCLabProtocol', 'Invalid or missing TCLab response. Heater session stopped.');
end
sample = str2double(reply(2:end));
if original
    sample(5) = 25;
end
if any(~isfinite(sample)) || sample(5) < 0 || sample(5) > 80 || ...
        sample(3) < 0 || sample(3) > sample(5) || ~ismember(sample(4), [0 1])
    error('Paws:TCLabSample', 'Invalid TCLab sample. Heater session stopped.');
end
end

function publishSample(path, sequence, sample)
pending = [path, '.pending'];
file = fopen(pending, 'w');
if file == -1
    return
end
fprintf(file, '%d %.2f %.2f %d %d\n', sequence, sample(1:4));
fclose(file);
% Windows can hold the previous sample open while Pygame reads it.
for attempt = 1:3
    if movefile(pending, path, 'f')
        return
    end
    pause(0.02);
end
end

function stopHeater(connection)
try
    writeline(connection, 'STOP');
catch
    % The Uno watchdog also stops output if the serial port is unavailable.
end
end
