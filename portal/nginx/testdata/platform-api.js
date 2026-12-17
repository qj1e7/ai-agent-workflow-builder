// Answers ?status= after ?wait= milliseconds. With ?stream= it opens a live stream, sends one event and stays open that long.
function answer(r) {
  if (r.args.stream) {
    r.headersOut['Content-Type'] = 'text/event-stream'
    r.status = 200
    r.sendHeader()
    r.send('data: started\n\n')
    setTimeout(() => r.finish(), Number(r.args.stream))
    return
  }
  setTimeout(() => r.return(Number(r.args.status || 200), 'answered'), Number(r.args.wait || 0))
}

export default { answer }
