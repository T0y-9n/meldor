/* SPDX-License-Identifier: GPL-3.0-or-later */

/* The operator supplies packed face-local triangles, in native doubles.
 * A copy also handles byte buffers that start at an unaligned address. */
extern "C" int polaris_panel_plan(const double *triangles,
                                  size_t count,
                                  size_t host_count,
                                  double width,
                                  double height,
                                  double requested,
                                  double keep,
                                  int through,
                                  double tolerance,
                                  double *out);

static PyObject *bpy_polaris_panel_plan(PyObject * /*self*/, PyObject *args)
{
  Py_buffer buf{};
  Py_ssize_t host_count;
  double width, height, requested, keep, tolerance;
  int through;
  if (!PyArg_ParseTuple(args,
                        "y*nddddpd:polaris_panel_plan",
                        &buf,
                        &host_count,
                        &width,
                        &height,
                        &requested,
                        &keep,
                        &through,
                        &tolerance))
  {
    return nullptr;
  }
  constexpr Py_ssize_t stride = 9 * sizeof(double);
  if (buf.len <= 0 || buf.len % stride != 0 || buf.len / stride > 500000 ||
      host_count < 1 || host_count > buf.len / stride)
  {
    PyBuffer_Release(&buf);
    PyErr_SetString(PyExc_ValueError, "Expected between 1 and 500000 complete triangles");
    return nullptr;
  }
  const size_t count = size_t(buf.len / stride);
  std::vector<double> input(count * 9);
  std::memcpy(input.data(), buf.buf, size_t(buf.len));
  PyBuffer_Release(&buf);

  double values[7]{};
  const int code = polaris_panel_plan(
      input.data(), count, size_t(host_count), width, height, requested, keep, through, tolerance, values);
  return Py_BuildValue("(iddddddd)",
                       code,
                       values[0],
                       values[1],
                       values[2],
                       values[3],
                       values[4],
                       values[5],
                       values[6]);
}
